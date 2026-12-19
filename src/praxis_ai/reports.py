"""Reports whose every figure comes with the query that produced it.

Code computes the figures. The model never types a number into a report: it can
ask for a report through a tool and then describe it. Each query returns one
value and can be run again as written, through the guarded SQL tool, to check
the figure.
"""

from typing import Literal

from sqlalchemy import Connection, text

from praxis_ai.seed import AS_OF

ReportKind = Literal["spend", "ageing", "exceptions"]

# The business date, written into each query so the query stands on its own.
TODAY = f"DATE '{AS_OF.isoformat()}'"

UNPAID = "NOT EXISTS (SELECT 1 FROM payments p WHERE p.invoice_id = i.id)"

AGEING_BUCKETS = {
    "Not yet due": f"i.due_date >= {TODAY}",
    "1 to 30 days overdue": f"i.due_date < {TODAY} AND i.due_date >= {TODAY} - 30",
    "31 to 60 days overdue": (
        f"i.due_date < {TODAY} - 30 AND i.due_date >= {TODAY} - 60"
    ),
    "More than 60 days overdue": f"i.due_date < {TODAY} - 60",
    # The total of the three rows above, so that nobody has to add them up.
    "All overdue": f"i.due_date < {TODAY}",
}

EXCEPTION_QUERIES = {
    "Invoices overdue and unpaid": (
        f"SELECT count(*) FROM invoices i WHERE i.due_date < {TODAY} AND {UNPAID}"
    ),
    "Invoices billed at a price different from the order": (
        "SELECT count(DISTINCT il.invoice_id) FROM invoice_lines il "
        "JOIN purchase_order_lines pol ON pol.id = il.purchase_order_line_id "
        "WHERE il.unit_price <> pol.unit_price"
    ),
    "Invoices billed for more than was received": (
        "SELECT count(DISTINCT il.invoice_id) FROM invoice_lines il "
        "JOIN purchase_order_lines pol ON pol.id = il.purchase_order_line_id "
        "WHERE il.quantity > pol.quantity_received"
    ),
    "Invoice numbers sent more than once by the same vendor": (
        "SELECT count(*) FROM (SELECT 1 FROM invoices "
        "GROUP BY vendor_id, invoice_number HAVING count(*) > 1) AS repeated"
    ),
}


def _queries(connection: Connection, kind: ReportKind) -> tuple[str, dict[str, str]]:
    if kind == "exceptions":
        return "Exceptions", EXCEPTION_QUERIES

    if kind == "ageing":
        queries = {}
        for label, condition in AGEING_BUCKETS.items():
            where = f"FROM invoices i WHERE {UNPAID} AND {condition}"
            queries[f"{label}: invoices"] = f"SELECT count(*) {where}"
            queries[f"{label}: amount"] = f"SELECT coalesce(sum(i.total), 0) {where}"
        return "Unpaid invoices by age", queries

    queries = {
        "Total invoiced": "SELECT sum(total) FROM invoices",
        "Total paid": "SELECT sum(amount) FROM payments",
        "Total unpaid": f"SELECT sum(i.total) FROM invoices i WHERE {UNPAID}",
    }
    top_vendors = connection.execute(
        text(
            "SELECT v.id, v.name FROM vendors v JOIN invoices i ON i.vendor_id = v.id "
            "GROUP BY v.id, v.name ORDER BY sum(i.total) DESC, v.id LIMIT 5"
        )
    )
    for vendor in top_vendors:
        queries[f"Invoiced by {vendor.name}"] = (
            f"SELECT sum(total) FROM invoices WHERE vendor_id = {vendor.id}"
        )
    return "Spend", queries


def build_report(connection: Connection, kind: ReportKind) -> dict:
    title, queries = _queries(connection, kind)
    return {
        "kind": kind,
        "title": title,
        "as_of": AS_OF.isoformat(),
        "figures": [
            {
                "label": label,
                "value": str(connection.scalar(text(query))),
                "query": query,
            }
            for label, query in queries.items()
        ],
    }
