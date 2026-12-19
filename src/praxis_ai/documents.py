"""Synthetic invoice documents, as text and PDF, rendered from the seeded data.

`python -m praxis_ai.documents` writes the versioned extraction set under
evaluation/invoices/v1 together with the expected value of every field.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

from fpdf import FPDF
from pypdf import PdfReader

from praxis_ai.seed import DEFAULT_SEED, Dataset, generate

BUYER = "Northgate Trading Ltd"
SET_DIRECTORY = Path("evaluation/invoices/v1")
SET_SIZE = 12


def expected_fields(dataset: Dataset, invoice_id: int) -> dict:
    """What a correct extraction of this invoice's document contains."""
    invoice = next(row for row in dataset.invoices if row["id"] == invoice_id)
    vendor = next(row for row in dataset.vendors if row["id"] == invoice["vendor_id"])
    order = next(
        row
        for row in dataset.purchase_orders
        if row["id"] == invoice["purchase_order_id"]
    )
    lines = [row for row in dataset.invoice_lines if row["invoice_id"] == invoice_id]
    return {
        "vendor_name": vendor["name"],
        "invoice_number": invoice["invoice_number"],
        "po_number": order["po_number"],
        "invoice_date": invoice["invoice_date"].isoformat(),
        "due_date": invoice["due_date"].isoformat(),
        "lines": [
            {
                "description": line["description"],
                "quantity": line["quantity"],
                "unit_price": f"{line['unit_price']:.2f}",
                "amount": f"{line['quantity'] * line['unit_price']:.2f}",
            }
            for line in lines
        ],
        "total": f"{invoice['total']:.2f}",
    }


def render_text(fields: dict, layout: int = 0) -> str:
    """Two layouts with different labels and column order, so that extraction
    cannot rely on one fixed position or wording."""
    if layout % 2 == 0:
        rows = [
            fields["vendor_name"],
            "INVOICE",
            "",
            f"Invoice number: {fields['invoice_number']}",
            f"Invoice date:   {fields['invoice_date']}",
            f"Due date:       {fields['due_date']}",
            f"Purchase order: {fields['po_number']}",
            f"Bill to:        {BUYER}",
            "",
            f"{'Description':<32}{'Qty':>5}{'Unit price':>12}{'Amount':>12}",
        ]
        rows += [
            f"{line['description']:<32}{line['quantity']:>5}"
            f"{line['unit_price']:>12}{line['amount']:>12}"
            for line in fields["lines"]
        ]
        rows += ["", f"Total due: {fields['total']} EUR"]
    else:
        rows = [
            f"TAX INVOICE {fields['invoice_number']}",
            f"Customer: {BUYER}",
            f"Supplier: {fields['vendor_name']}",
            "",
            f"Issued {fields['invoice_date']}    Payment due {fields['due_date']}",
            f"Your order reference: {fields['po_number']}",
            "",
            "No | Item | Quantity | Price each | Line total",
        ]
        rows += [
            f"{number} | {line['description']} | {line['quantity']} | "
            f"{line['unit_price']} | {line['amount']}"
            for number, line in enumerate(fields["lines"], start=1)
        ]
        rows += ["", f"Amount payable: EUR {fields['total']}"]
    return "\n".join(rows) + "\n"


def render_pdf(text: str) -> bytes:
    pdf = FPDF(format="A4")
    pdf.set_creation_date(datetime(2026, 12, 1, tzinfo=UTC))
    pdf.add_page()
    pdf.set_font("Courier", size=10)
    for row in text.splitlines():
        pdf.cell(0, 5, row, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def read_document(path: Path) -> str:
    """The text of a .txt or .pdf document, one row per line."""
    if path.suffix == ".pdf":
        pages = [page.extract_text() for page in PdfReader(path).pages]
        return "\n".join(pages).strip() + "\n"
    return path.read_text()


def build_set(seed: int = DEFAULT_SEED) -> dict[str, bytes]:
    """File name to content for the whole set, including expected.json."""
    dataset = generate(seed)
    files: dict[str, bytes] = {}
    expected: dict[str, dict] = {}
    for index, invoice in enumerate(dataset.invoices[:SET_SIZE]):
        fields = expected_fields(dataset, invoice["id"])
        text = render_text(fields, layout=index)
        stem = f"invoice-{invoice['id']:03d}"
        files[f"{stem}.txt"] = text.encode()
        files[f"{stem}.pdf"] = render_pdf(text)
        expected[f"{stem}.txt"] = expected[f"{stem}.pdf"] = fields
    files["expected.json"] = (json.dumps(expected, indent=2) + "\n").encode()
    return files


def main() -> None:
    SET_DIRECTORY.mkdir(parents=True, exist_ok=True)
    files = build_set()
    for name, content in files.items():
        (SET_DIRECTORY / name).write_bytes(content)
    print(f"Wrote {len(files)} files to {SET_DIRECTORY}")


if __name__ == "__main__":
    main()
