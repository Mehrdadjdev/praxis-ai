"""Seeded generator for the synthetic accounts-payable data.

The same seed always produces the same rows. A few invoices are deliberately
wrong, and the generator returns a list of them so tests and benchmarks know
what the agent is supposed to find. That list is never stored in the database.
"""

import argparse
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from random import Random

from sqlalchemy import Connection, func, insert, select, text

from praxis_ai.db import DatabaseSettings, create_database_engine
from praxis_ai.models import (
    Invoice,
    InvoiceLine,
    Payment,
    PurchaseOrder,
    PurchaseOrderLine,
    Vendor,
)

DEFAULT_SEED = 7
# The generator's "today". Fixed, so that overdue means the same thing on every run.
AS_OF = date(2026, 12, 1)

VENDOR_COUNT = 12
PURCHASE_ORDER_COUNT = 40
INVOICED_ORDER_COUNT = 36
PLANTED = {
    "overdue": 4,
    "price_mismatch": 3,
    "quantity_mismatch": 2,
    "duplicate_invoice": 3,
}

VENDOR_NAMES = [
    "Alder Office Supply",
    "Birchfield Logistics",
    "Cobalt Network Systems",
    "Dunmore Cleaning Services",
    "Elmstead Print Works",
    "Fennick Hardware",
    "Garnet Catering",
    "Hollis Furniture",
    "Ironbridge Software",
    "Juniper Facilities",
    "Kestrel Packaging",
    "Larkspur Electrical",
]
CATALOG = [
    ("Laptop 14 inch", "1240.00"),
    ("Monitor 27 inch", "310.00"),
    ("Office chair", "185.00"),
    ("Standing desk", "540.00"),
    ("Printer paper, box of 5 reams", "24.50"),
    ("Toner cartridge", "79.00"),
    ("Network switch, 24 port", "420.00"),
    ("Ethernet cable, 5 m", "8.90"),
    ("Cleaning service, monthly", "650.00"),
    ("Shipping cartons, pack of 50", "62.00"),
    ("Software licence, annual seat", "228.00"),
    ("Catering, per person", "17.50"),
]

# Parents before children, so foreign keys are satisfied on insert.
TABLES = [Vendor, PurchaseOrder, PurchaseOrderLine, Invoice, InvoiceLine, Payment]


@dataclass(frozen=True)
class PlantedException:
    kind: str
    invoice_id: int
    detail: str


@dataclass
class Dataset:
    vendors: list[dict] = field(default_factory=list)
    purchase_orders: list[dict] = field(default_factory=list)
    purchase_order_lines: list[dict] = field(default_factory=list)
    invoices: list[dict] = field(default_factory=list)
    invoice_lines: list[dict] = field(default_factory=list)
    payments: list[dict] = field(default_factory=list)
    exceptions: list[PlantedException] = field(default_factory=list)

    def row_counts(self) -> dict[str, int]:
        return {
            model.__tablename__: len(getattr(self, model.__tablename__))
            for model in TABLES
        }


def _cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def generate(seed: int = DEFAULT_SEED) -> Dataset:
    rng = Random(seed)
    data = Dataset()

    for vendor_id, name in enumerate(VENDOR_NAMES[:VENDOR_COUNT], start=1):
        data.vendors.append(
            {
                "id": vendor_id,
                "name": name,
                "payment_terms_days": rng.choice([14, 30, 45, 60]),
                "status": "active",
            }
        )
    terms = {vendor["id"]: vendor["payment_terms_days"] for vendor in data.vendors}

    # Decide up front which invoiced orders carry which planted exception.
    kinds = [kind for kind, count in PLANTED.items() for _ in range(count)]
    chosen = rng.sample(range(1, INVOICED_ORDER_COUNT + 1), len(kinds))
    planted = dict(zip(chosen, kinds, strict=True))

    for order_id in range(1, PURCHASE_ORDER_COUNT + 1):
        vendor_id = rng.randint(1, VENDOR_COUNT)
        invoiced = order_id <= INVOICED_ORDER_COUNT
        kind = planted.get(order_id)

        # Dates are chosen so that an invoice is overdue only when planted as such.
        if kind == "overdue":
            due_date = AS_OF - timedelta(days=rng.randint(5, 40))
            invoice_date = due_date - timedelta(days=terms[vendor_id])
        elif kind:
            invoice_date = AS_OF - timedelta(days=rng.randint(4, 10))
            due_date = invoice_date + timedelta(days=terms[vendor_id])
        else:
            invoice_date = AS_OF - timedelta(days=rng.randint(5, 100))
            due_date = invoice_date + timedelta(days=terms[vendor_id])
        order_date = invoice_date - timedelta(days=rng.randint(5, 15))

        data.purchase_orders.append(
            {
                "id": order_id,
                "po_number": f"PO-{order_id:04d}",
                "vendor_id": vendor_id,
                "order_date": order_date,
                "status": "closed" if invoiced else "open",
            }
        )
        order_lines = []
        items = rng.sample(CATALOG, rng.randint(1, 4))
        for line_number, (description, base_price) in enumerate(items, start=1):
            quantity = rng.randint(1, 20)
            order_lines.append(
                {
                    "id": len(data.purchase_order_lines) + len(order_lines) + 1,
                    "purchase_order_id": order_id,
                    "line_number": line_number,
                    "description": description,
                    "quantity": quantity,
                    "unit_price": _cents(
                        Decimal(base_price) * Decimal(rng.randint(90, 110)) / 100
                    ),
                    "quantity_received": quantity if invoiced else 0,
                }
            )
        data.purchase_order_lines.extend(order_lines)
        if not invoiced:
            continue

        invoice = {
            "id": len(data.invoices) + 1,
            "invoice_number": f"INV-{vendor_id:02d}-{order_id:04d}",
            "vendor_id": vendor_id,
            "purchase_order_id": order_id,
            "invoice_date": invoice_date,
            "due_date": due_date,
            "total": Decimal("0.00"),
            "status": "received",
        }
        lines = [
            {
                "invoice_id": invoice["id"],
                "purchase_order_line_id": order_line["id"],
                "line_number": order_line["line_number"],
                "description": order_line["description"],
                "quantity": order_line["quantity"],
                "unit_price": order_line["unit_price"],
            }
            for order_line in order_lines
        ]

        if kind == "overdue":
            detail = f"due {due_date.isoformat()} and unpaid"
        elif kind == "price_mismatch":
            line = rng.choice(lines)
            ordered_price = line["unit_price"]
            line["unit_price"] = _cents(
                ordered_price * Decimal(rng.choice([105, 110, 115])) / 100
            )
            detail = (
                f"line {line['line_number']} billed at {line['unit_price']}, "
                f"ordered at {ordered_price}"
            )
        elif kind == "quantity_mismatch":
            order_line = rng.choice(order_lines)
            order_line["quantity_received"] = max(
                0, order_line["quantity"] - rng.randint(1, 3)
            )
            detail = (
                f"line {order_line['line_number']} bills {order_line['quantity']}, "
                f"received {order_line['quantity_received']}"
            )
        else:
            detail = ""

        invoice["total"] = sum(
            (line["quantity"] * line["unit_price"] for line in lines), Decimal("0.00")
        )
        data.invoices.append(invoice)
        data.invoice_lines.extend(lines)

        if kind == "duplicate_invoice":
            # The vendor sends the same invoice again three days later.
            copy = {
                **invoice,
                "id": invoice["id"] + 1,
                "invoice_date": invoice_date + timedelta(days=3),
                "due_date": due_date + timedelta(days=3),
            }
            data.invoices.append(copy)
            data.invoice_lines.extend(
                {**line, "invoice_id": copy["id"]} for line in lines
            )
            data.exceptions.append(
                PlantedException(kind, copy["id"], f"repeats invoice {invoice['id']}")
            )
        elif kind:
            data.exceptions.append(PlantedException(kind, invoice["id"], detail))
        elif due_date < AS_OF or rng.random() < 0.4:
            # Everything past due is paid, and so are some invoices not yet due.
            paid_on = min(due_date, AS_OF) - timedelta(days=rng.randint(0, 4))
            data.payments.append(
                {
                    "id": len(data.payments) + 1,
                    "invoice_id": invoice["id"],
                    "paid_on": max(paid_on, invoice_date),
                    "amount": invoice["total"],
                }
            )
            invoice["status"] = "paid"

    for line_id, line in enumerate(data.invoice_lines, start=1):
        line["id"] = line_id
    return data


def load(connection: Connection, dataset: Dataset) -> None:
    """Insert the dataset into empty tables and move each id sequence past it."""
    for model in TABLES:
        if connection.scalar(select(func.count()).select_from(model)):
            raise RuntimeError(
                f"{model.__tablename__} already has rows. Seed an empty database."
            )
    for model in TABLES:
        table = model.__tablename__
        connection.execute(insert(model), getattr(dataset, table))
        connection.execute(
            text(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                f"(SELECT max(id) FROM {table}))"
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()

    dataset = generate(args.seed)
    engine = create_database_engine(DatabaseSettings(), role="owner")
    try:
        with engine.begin() as connection:
            load(connection, dataset)
    finally:
        engine.dispose()

    print(f"Seed {args.seed}, as of {AS_OF.isoformat()}")
    for table, count in dataset.row_counts().items():
        print(f"  {table}: {count}")
    for kind, count in Counter(item.kind for item in dataset.exceptions).items():
        print(f"  planted {kind}: {count}")


if __name__ == "__main__":
    main()
