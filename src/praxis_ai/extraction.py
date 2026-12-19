"""Turn an invoice document into a validated record.

The model proposes JSON. Code decides whether to accept it, in three checks:

1. shape and arithmetic, by the Pydantic schema
2. grounding: every extracted value must appear in the document
3. references: the vendor and purchase order must exist in the database

Output that fails 1 or 2 is sent back to the model with the reason, up to
MAX_ATTEMPTS. Only an extraction that passes all three is stored.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    ValidationError,
    model_validator,
)
from sqlalchemy import Connection, Engine, insert, text

from praxis_ai.llm import Model
from praxis_ai.models import InvoiceExtraction

MAX_ATTEMPTS = 3

SYSTEM_PROMPT = """\
You extract data from one supplier invoice. Reply with JSON only.

- vendor_name is the company that issued the invoice, not the customer it bills.
- Copy numbers, names and descriptions exactly as written in the document.
- Dates are YYYY-MM-DD. Amounts are plain decimals such as 1240.00.
- Each line has description, quantity, unit_price and amount.
- total is the amount payable for the whole invoice.
- po_number is the purchase order reference, or null when the invoice has none.
"""


# Two decimal places at most, stored with exactly two: 1439.1 becomes 1439.10.
Money = Annotated[
    Decimal,
    Field(ge=0, decimal_places=2),
    AfterValidator(lambda value: value.quantize(Decimal("0.01"))),
]


class ExtractedLine(BaseModel):
    description: str = Field(min_length=1)
    quantity: int = Field(gt=0)
    unit_price: Money
    amount: Money

    @model_validator(mode="after")
    def amount_is_quantity_times_price(self):
        if self.quantity * self.unit_price != self.amount:
            raise ValueError(
                f"amount {self.amount} is not quantity {self.quantity} "
                f"times unit_price {self.unit_price}"
            )
        return self


class ExtractedInvoice(BaseModel):
    vendor_name: str = Field(min_length=1)
    invoice_number: str = Field(min_length=1)
    po_number: str | None
    invoice_date: date
    due_date: date
    lines: list[ExtractedLine] = Field(min_length=1)
    total: Money

    @model_validator(mode="after")
    def totals_and_dates_agree(self):
        line_sum = sum(line.amount for line in self.lines)
        if line_sum != self.total:
            raise ValueError(f"total {self.total} is not the sum of lines {line_sum}")
        if self.due_date < self.invoice_date:
            raise ValueError("due_date is before invoice_date")
        return self


@dataclass(frozen=True)
class Extraction:
    invoice: ExtractedInvoice
    # Field name to the 1-based line of the document where its value was found.
    locations: dict[str, int]
    attempts: int


class ExtractionFailed(Exception):
    """No valid extraction after all attempts, or the references do not exist."""

    def __init__(self, errors: list[str], attempts: int):
        super().__init__("; ".join(errors))
        self.errors = errors
        self.attempts = attempts


def locate(
    invoice: ExtractedInvoice, document: str
) -> tuple[dict[str, int], list[str]]:
    """Find where each value sits in the document.

    Returns the locations and the fields that could not be found. A value the
    document does not contain was invented by the model.
    """
    rows = document.splitlines()

    def find(value: str, last: bool = False) -> int | None:
        numbered = list(enumerate(rows, start=1))
        for number, row in reversed(numbered) if last else numbered:
            if value in row:
                return number
        return None

    wanted = {
        "vendor_name": find(invoice.vendor_name),
        "invoice_number": find(invoice.invoice_number),
        "invoice_date": find(invoice.invoice_date.isoformat()),
        "due_date": find(invoice.due_date.isoformat()),
        # The total is at the bottom. A line amount higher up can equal it.
        "total": find(f"{invoice.total:.2f}", last=True),
    }
    if invoice.po_number is not None:
        wanted["po_number"] = find(invoice.po_number)
    for index, line in enumerate(invoice.lines):
        number = find(line.description)
        row = rows[number - 1] if number else ""
        values = (str(line.quantity), f"{line.unit_price:.2f}", f"{line.amount:.2f}")
        wanted[f"lines[{index}]"] = (
            number if all(value in row.split() for value in values) else None
        )

    missing = [name for name, number in wanted.items() if number is None]
    return {name: number for name, number in wanted.items() if number}, missing


def extract(model: Model, document: str) -> Extraction:
    """Ask the model for the invoice and retry with the reason when it is wrong."""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": document},
    ]
    errors: list[str] = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        reply = model.chat(messages, schema=ExtractedInvoice.model_json_schema())
        content = reply.get("content") or ""
        try:
            invoice = ExtractedInvoice.model_validate_json(content)
        except ValidationError as error:
            errors = [
                f"{'.'.join(str(part) for part in item['loc']) or 'invoice'}: "
                f"{item['msg']}"
                for item in error.errors()
            ]
        else:
            locations, missing = locate(invoice, document)
            if not missing:
                return Extraction(invoice, locations, attempt)
            errors = [f"{name}: this value is not in the document" for name in missing]

        messages += [
            {"role": "assistant", "content": content},
            {
                "role": "user",
                "content": "That output was rejected:\n"
                + "\n".join(f"- {error}" for error in errors)
                + "\nRead the document again and reply with corrected JSON.",
            },
        ]
    raise ExtractionFailed(errors, MAX_ATTEMPTS)


def reference_errors(connection: Connection, invoice: ExtractedInvoice) -> list[str]:
    """Check the vendor and purchase order against the database. Read-only."""
    vendor_id = connection.scalar(
        text("SELECT id FROM vendors WHERE name = :name"),
        {"name": invoice.vendor_name},
    )
    if vendor_id is None:
        return [f"vendor_name: no vendor named {invoice.vendor_name!r}"]
    if invoice.po_number is None:
        return []
    order_vendor_id = connection.scalar(
        text("SELECT vendor_id FROM purchase_orders WHERE po_number = :number"),
        {"number": invoice.po_number},
    )
    if order_vendor_id is None:
        return [f"po_number: no purchase order {invoice.po_number!r}"]
    if order_vendor_id != vendor_id:
        return [f"po_number: {invoice.po_number} belongs to a different vendor"]
    return []


def intake(
    model: Model, source_name: str, document: str, *, readonly: Engine, app: Engine
) -> int:
    """Extract, check references and store. Returns the id of the stored extraction.

    Raises ExtractionFailed and stores nothing when any check fails. A stored
    extraction records what a document says. It is not an invoice yet.
    """
    extraction = extract(model, document)
    with readonly.connect() as connection:
        errors = reference_errors(connection, extraction.invoice)
    if errors:
        raise ExtractionFailed(errors, extraction.attempts)

    with app.begin() as connection:
        return connection.scalar(
            insert(InvoiceExtraction)
            .values(
                source_name=source_name,
                source_sha256=hashlib.sha256(document.encode()).hexdigest(),
                model=model.name,
                attempts=extraction.attempts,
                payload=json.loads(extraction.invoice.model_dump_json()),
                locations=extraction.locations,
            )
            .returning(InvoiceExtraction.id)
        )
