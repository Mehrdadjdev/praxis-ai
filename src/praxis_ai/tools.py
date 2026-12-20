"""The agent's tools.

Every tool takes validated arguments and one database connection that belongs
to the read-only role, inside a read-only transaction with a statement timeout.
No tool changes data. The draft tools return a proposed action and write nothing.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import sqlglot
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError
from sqlglot import exp

from praxis_ai.actions import (
    Action,
    ApprovePayment,
    HoldInvoice,
    Reason,
    SetVendorStatus,
)
from praxis_ai.models import (
    INVOICE_STATUSES,
    PURCHASE_ORDER_STATUSES,
    VENDOR_STATUSES,
    Base,
)
from praxis_ai.reports import ReportKind, build_report
from praxis_ai.seed import AS_OF

ROW_LIMIT = 50
# How often one query is corrected by the code before its error goes to the model.
MAX_REPAIRS = 3
COLUMN_NAMES = {
    column.name for table in Base.metadata.tables.values() for column in table.columns
}
# Each foreign key column and the table whose id it holds, read from the models:
# invoice_id -> invoices, purchase_order_line_id -> purchase_order_lines.
KEY_TABLES = {
    column.name: key.column.table.name
    for table in Base.metadata.tables.values()
    for column in table.columns
    for key in column.foreign_keys
}
STATEMENT_TIMEOUT_MS = 5000

# Anything that writes, locks or is not understood as a plain query.
FORBIDDEN_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Into,
    exp.Lock,
    exp.Command,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
)
# The data has a fixed business date. The server's clock would give other answers,
# so "today" in a query is read as that date and any other clock is refused.
TODAY_NODES = {exp.CurrentDate: "DATE", exp.CurrentTimestamp: "TIMESTAMP"}
CLOCK_NODES = (exp.CurrentTime, exp.Localtime, exp.Localtimestamp)
CLOCK_FUNCTIONS = {
    "clock_timestamp",
    "statement_timestamp",
    "transaction_timestamp",
    "timeofday",
}
# PostgreSQL also reads the clock for these words cast to a date, and for age()
# with one argument.
CLOCK_TEXT = {"now", "today", "tomorrow", "yesterday"}
# The tables with one row per line, and the amounts that belong to a whole
# invoice or payment.
LINE_TABLES = {"invoice_lines", "purchase_order_lines"}
WHOLE_AMOUNTS = {"total", "amount"}
ANSI = re.compile(r"\x1b\[[0-9;]*m")
CUT_SHORT = re.compile(r"(=|<>|<|>|\bLIKE|\bIN)\s*$", re.IGNORECASE)
STRAIGHT_QUOTES = str.maketrans("\u2018\u2019\u201c\u201d", "''\"\"")
CLOCK_WORDS = re.compile(r"\b(current_date|current_timestamp|now\s*\()", re.IGNORECASE)


class ToolError(Exception):
    """A refusal or failure, worded so the model can read it and try again."""


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


def plain(value: object) -> object:
    """Rows as JSON-ready values: dates and decimals become strings."""
    return json.loads(json.dumps(value, default=str))


# --- Guarded SQL ---------------------------------------------------------------


class RunSql(Arguments):
    query: str = Field(description="One PostgreSQL SELECT statement.")


def guard_select(query: str) -> str:
    """Return the query if it is exactly one read-only SELECT, else refuse.

    This check gives the model a clear refusal. The read-only database role is
    what actually makes writing impossible.
    """
    # Some models type curly quotes, which SQL does not know.
    query = query.translate(STRAIGHT_QUOTES)
    try:
        statements = [s for s in sqlglot.parse(query, read="postgres") if s]
    except sqlglot.errors.SqlglotError as error:
        # sqlglot underlines the place with terminal colour codes.
        message = f"The SQL could not be parsed: {ANSI.sub('', str(error))}"
        if CUT_SHORT.search(query):
            # A double quote inside the query ended the tool call's JSON text.
            message += (
                " The query stops before its value. Put text in single quotes, "
                "never double quotes: status = 'paid'."
            )
        raise ToolError(message) from error
    if len(statements) != 1:
        raise ToolError("Send exactly one SQL statement.")
    statement = statements[0]
    if not isinstance(statement, exp.Query) or statement.find(*FORBIDDEN_NODES):
        raise ToolError("Only a single read-only SELECT statement is allowed.")
    statement = statement.transform(_business_date)
    uses_clock = (
        statement.find(*CLOCK_NODES)
        or any(_reads_clock(node) for node in statement.find_all(exp.Func))
        or any(
            node.is_string and node.name.strip().lower() in CLOCK_TEXT
            for node in statement.find_all(exp.Literal)
        )
    )
    if uses_clock:
        raise ToolError(
            f"Do not use the server's clock. Today is {AS_OF.isoformat()} in this "
            f"data: write DATE '{AS_OF.isoformat()}' instead."
        )
    if (unknown := _unknown_status(statement)) is not None:
        # Such a filter would match nothing, and "no rows" reads like an answer.
        raise ToolError(
            f"There is no status '{unknown}'. Invoice statuses: "
            f"{_values(INVOICE_STATUSES)}. Vendor statuses: "
            f"{_values(VENDOR_STATUSES)}. Purchase order statuses: "
            f"{_values(PURCHASE_ORDER_STATUSES)}. An invoice is unpaid while "
            "status != 'paid'."
        )
    if _status_compared_by_order(statement):
        raise ToolError(
            "A status cannot be compared with < or >. Use = or !=, for example "
            "status != 'paid'."
        )
    if _sums_a_total_once_per_line(statement):
        # Such a sum is too high, and nothing in the result shows it.
        raise ToolError(
            "This query adds up an invoice total or a payment amount while "
            "joining a line table, so each one is counted once per line and the "
            "sum is too high. Add up total FROM invoices, or amount FROM "
            "payments, without joining invoice_lines or purchase_order_lines."
        )
    if (keys := _keys_of_different_tables(statement)) is not None:
        # Such a join runs and returns rows that mean nothing.
        raise ToolError(
            f"{keys[0]} is an id of {keys[1]}, and {keys[2]} is an id of "
            f"{keys[3]}. They are never equal by meaning. A column named "
            "invoice_id holds invoices.id, purchase_order_id holds "
            "purchase_orders.id, purchase_order_line_id holds "
            "purchase_order_lines.id and vendor_id holds vendors.id."
        )
    return statement.sql(dialect="postgres")


def _keys_of_different_tables(
    statement: exp.Expression,
) -> tuple[str, str, str, str] | None:
    """The first two key columns compared with each other that belong to
    different tables, each with its table.

    A model looking for orders without an invoice wrote purchase_orders.id NOT
    IN (SELECT purchase_order_line_id FROM invoice_lines). That runs, and its
    count of zero reads like an answer.
    """
    tables = {
        table.alias_or_name.lower(): table.name.lower()
        for table in statement.find_all(exp.Table)
    }

    def home(column: exp.Column) -> str | None:
        name = column.name.lower()
        if name in KEY_TABLES:
            return KEY_TABLES[name]
        if name != "id":
            return None
        if column.table:
            table = tables.get(column.table.lower())
        else:
            # A bare id belongs to the one table its SELECT reads, if it is one.
            select = column.find_ancestor(exp.Select)
            read = _tables_read(select) if select is not None else set()
            table = next(iter(read)) if len(read) == 1 else None
        return table if table in Base.metadata.tables else None

    pairs = [(node.this, node.expression) for node in statement.find_all(exp.EQ)]
    for node in statement.find_all(exp.In):
        inner = node.args.get("query")
        inner = inner.this if isinstance(inner, exp.Subquery) else inner
        if isinstance(inner, exp.Select) and len(inner.expressions) == 1:
            pairs.append((node.this, inner.expressions[0].unalias()))
    for left, right in pairs:
        if not (isinstance(left, exp.Column) and isinstance(right, exp.Column)):
            continue
        one, other = home(left), home(right)
        if one and other and one != other:
            return left.sql(), one, right.sql(), other
    return None


def _tables_read(select: exp.Select) -> set[str]:
    """The tables a SELECT names in its own FROM and JOINs."""
    sources = [select.args.get("from_"), *(select.args.get("joins") or [])]
    return {
        source.this.name.lower()
        for source in sources
        if source is not None and isinstance(source.this, exp.Table)
    }


def _sums_a_total_once_per_line(statement: exp.Expression) -> bool:
    """Whether SUM or AVG runs over an amount of the invoice or the payment in
    a SELECT that also joins their lines. The join repeats the invoice for
    every line, so a total of 100 on three lines adds up to 300."""
    for select in statement.find_all(exp.Select):
        if not _tables_read(select) & LINE_TABLES:
            continue
        for total in select.find_all(exp.Sum, exp.Avg):
            # An aggregate inside a subquery belongs to that subquery.
            if total.find_ancestor(exp.Select) is select and any(
                column.name.lower() in WHOLE_AMOUNTS
                for column in total.find_all(exp.Column)
            ):
                return True
    return False


def _reads_clock(function: exp.Func) -> bool:
    name = function.name.lower() or function.sql_name().lower()
    if name == "age":
        return len(list(function.iter_expressions())) == 1
    return name in CLOCK_FUNCTIONS


def _business_date(node: exp.Expression) -> exp.Expression:
    """CURRENT_DATE, CURRENT_TIMESTAMP and now() become the business date."""
    kind = TODAY_NODES.get(type(node))
    if kind is None:
        return node
    return exp.cast(exp.Literal.string(AS_OF.isoformat()), kind)


def _values(statuses: tuple[str, ...]) -> str:
    return " | ".join(f"'{status}'" for status in statuses)


def _is_status(node: object) -> bool:
    return isinstance(node, exp.Column) and node.name.lower() == "status"


def _status_compared_by_order(statement: exp.Expression) -> bool:
    """Whether a status is compared with < or >, which a model writes by
    mistake for "not equal" and which silently matches the wrong rows."""
    return any(
        _is_status(node.this) or _is_status(node.expression)
        for node in statement.find_all(exp.LT, exp.LTE, exp.GT, exp.GTE)
    )


def _unknown_status(statement: exp.Expression) -> str | None:
    """The first text a status column is compared with that no status has."""
    known = {*INVOICE_STATUSES, *VENDOR_STATUSES, *PURCHASE_ORDER_STATUSES}
    for node in statement.find_all(exp.EQ, exp.NEQ, exp.In):
        sides = [node.this, *node.expressions, node.args.get("expression")]
        if not any(_is_status(side) for side in sides):
            continue
        for side in sides:
            is_text = isinstance(side, exp.Literal) and side.is_string
            if is_text and side.this not in known:
                return side.this
    return None


def _unknown_vendor(connection: Connection, query: str) -> str | None:
    """Why a filter on the vendor name can match nothing, if it cannot.

    "How much do we owe Juniper?" becomes name = 'Juniper', which finds no
    rows, and no rows reads like "we owe nothing". The model is told the full
    name instead.
    """
    statement = sqlglot.parse_one(query, read="postgres")
    for node in statement.find_all(exp.EQ, exp.In):
        sides = [node.this, *node.expressions, node.args.get("expression")]
        if not any(
            isinstance(s, exp.Column) and s.name.lower() == "name" for s in sides
        ):
            continue
        for side in sides:
            if not (isinstance(side, exp.Literal) and side.is_string):
                continue
            close = connection.scalars(
                text(
                    "SELECT name FROM vendors WHERE name = :name "
                    "OR name ILIKE '%' || :name || '%' ORDER BY name = :name DESC, name"
                ),
                {"name": side.this},
            ).all()
            if side.this in close:
                continue
            if not close:
                return f"There is no vendor named '{side.this}'."
            names = ", ".join(f"'{name}'" for name in close)
            return (
                f"There is no vendor named exactly '{side.this}'. Vendors with that "
                f"in their name: {names}. Use the full name."
            )
    return None


def run_sql(connection: Connection, arguments: RunSql) -> dict:
    query = guard_select(arguments.query)
    if (unknown := _unknown_vendor(connection, query)) is not None:
        raise ToolError(unknown)
    notes = []
    for _ in range(MAX_REPAIRS):
        try:
            # A savepoint, so that the connection survives a query that fails.
            with connection.begin_nested():
                result = _limited(connection, query)
            break
        except DBAPIError as error:
            repaired = _repair(query, error)
            if repaired is None:
                raise ToolError(_explain(query, error)) from error
            # The repaired query passes the same checks as any other.
            query, note = guard_select(repaired[0]), repaired[1]
            notes.append(note)
    else:
        result = _limited(connection, query)
    if CLOCK_WORDS.search(arguments.query):
        notes.append(
            f"The current date was read as {AS_OF.isoformat()}, today in this data."
        )
    rows = [list(row) for row in result]
    answer = {
        "columns": list(result.keys()),
        "rows": plain(rows[:ROW_LIMIT]),
        "row_count": min(len(rows), ROW_LIMIT),
        "truncated": len(rows) > ROW_LIMIT,
    }
    if notes:
        # The query as it ran, so that a reviewer can run the same one.
        answer |= {"note": " ".join(notes), "query_run": query}
    return answer


WRAP = "SELECT * FROM ("


def _limited(connection: Connection, query: str):
    # One extra row tells us whether the result was cut off.
    return connection.execute(text(f"{WRAP}{query}) AS guarded LIMIT {ROW_LIMIT + 1}"))


def _explain(query: str, error: DBAPIError) -> str:
    """PostgreSQL's message, its hint, and the place in the query it points at."""
    diagnostics = getattr(error.orig, "diag", None)
    reason = str(error.orig).strip().splitlines()[0]
    message = f"The database rejected the query: {reason}"
    if hint := getattr(diagnostics, "message_hint", None):
        message += f" Hint: {hint}"
    if position := getattr(diagnostics, "statement_position", None):
        at = int(position) - 1 - len(WRAP)
        if 0 <= at < len(query):
            message += (
                f" The error is at >>> in: {query[max(0, at - 40) : at]}"
                f">>>{query[at : at + 40]}"
            )
    return message


COMPARISONS = (
    exp.EQ,
    exp.NEQ,
    exp.LT,
    exp.LTE,
    exp.GT,
    exp.GTE,
    exp.In,
    exp.Like,
    exp.ILike,
    exp.Between,
)


def _repair(query: str, error: DBAPIError) -> tuple[str, str] | None:
    """A corrected query and a note, for two slips whose meaning is not in doubt.

    Both show up as PostgreSQL not finding a column. One is a SELECT-list name
    used in WHERE or HAVING, a habit from other databases. The other is text in
    double quotes, which SQL reads as a column name. The code puts it right and
    says so in the result, which is quicker and surer than asking the model to.
    """
    missing = re.search(r'column "(.+?)" does not exist', str(error.orig))
    if missing is None:
        return None
    name = missing[1].lower()
    statement = sqlglot.parse_one(query, read="postgres")
    named = {node.alias.lower(): node.this for node in statement.find_all(exp.Alias)}

    if name in named:
        misplaced = [
            column
            for clause in statement.find_all(exp.Where, exp.Having)
            for column in clause.find_all(exp.Column)
            if not column.table and column.name.lower() == name
        ]
        for column in misplaced:
            column.replace(named[name].copy())
        note = (
            f"'{missing[1]}' in WHERE or HAVING was read as the expression it "
            "names in the SELECT list."
        )
    else:
        # Only where a value is compared. A misspelt "totl" in the SELECT list
        # read as text would return rows that look like an answer.
        quoted = [
            column
            for column in statement.find_all(exp.Column)
            if column.this.quoted
            and not column.table
            and column.name.lower() not in COLUMN_NAMES | set(named)
            and isinstance(column.parent, COMPARISONS)
        ]
        if not quoted:
            return None
        for column in quoted:
            column.replace(exp.Literal.string(column.name))
        note = (
            "Text in double quotes was read as text. In SQL, text takes single "
            "quotes: 'paid'."
        )
    return statement.sql(dialect="postgres"), note


# --- Lookups -------------------------------------------------------------------


# Both are advertised as text first. Told that an id is an integer, a model that
# has only an invoice number makes an integer up from its digits.
INVOICE_ID = (
    "The invoice's id, a whole number, or its invoice number, text that starts "
    "with INV-. Pass it exactly as the task or a tool result gives it."
)
VENDOR_ID = "The vendor's id, a whole number, or the vendor's name."
AS_TEXT = {"type": ["string", "integer"]}
# Part of the two errors that list the ids a number or a name fits.
MORE_THAN_ONE = "more than one"


class InvoiceId(Arguments):
    invoice_id: int = Field(description=INVOICE_ID, json_schema_extra=AS_TEXT)


class PurchaseOrderNumber(Arguments):
    po_number: str = Field(description="For example PO-0007.")


def _invoice_row(connection: Connection, invoice_id: int) -> dict:
    row = connection.execute(
        text(
            "SELECT i.*, v.name AS vendor_name, v.status AS vendor_status, "
            "po.po_number, "
            "coalesce((SELECT sum(amount) FROM payments p "
            "          WHERE p.invoice_id = i.id), 0) AS paid "
            "FROM invoices i JOIN vendors v ON v.id = i.vendor_id "
            "LEFT JOIN purchase_orders po ON po.id = i.purchase_order_id "
            "WHERE i.id = :id"
        ),
        {"id": invoice_id},
    ).first()
    if row is None:
        raise ToolError(f"There is no invoice with id {invoice_id}.")
    return dict(row._mapping)


def get_invoice(connection: Connection, arguments: InvoiceId) -> dict:
    invoice = _invoice_row(connection, arguments.invoice_id)
    lines = connection.execute(
        text(
            "SELECT line_number, description, quantity, unit_price "
            "FROM invoice_lines WHERE invoice_id = :id ORDER BY line_number"
        ),
        {"id": arguments.invoice_id},
    )
    payments = connection.execute(
        text(
            "SELECT paid_on, amount FROM payments WHERE invoice_id = :id "
            "ORDER BY paid_on, id"
        ),
        {"id": arguments.invoice_id},
    )
    invoice["balance_due"] = invoice["total"] - invoice["paid"]
    invoice["lines"] = [dict(row._mapping) for row in lines]
    # With their dates, so that "when was it paid" needs no guess.
    invoice["payments"] = [dict(row._mapping) for row in payments]
    return plain(invoice)


def get_purchase_order(connection: Connection, arguments: PurchaseOrderNumber) -> dict:
    order = connection.execute(
        text(
            "SELECT po.*, v.name AS vendor_name FROM purchase_orders po "
            "JOIN vendors v ON v.id = po.vendor_id WHERE po.po_number = :number"
        ),
        {"number": arguments.po_number},
    ).first()
    if order is None:
        raise ToolError(f"There is no purchase order {arguments.po_number}.")
    lines = connection.execute(
        text(
            "SELECT line_number, description, quantity, unit_price, "
            "quantity_received FROM purchase_order_lines "
            "WHERE purchase_order_id = :id ORDER BY line_number"
        ),
        {"id": order.id},
    )
    invoices = connection.execute(
        text(
            "SELECT id, invoice_number, total, status FROM invoices "
            "WHERE purchase_order_id = :id ORDER BY id"
        ),
        {"id": order.id},
    )
    return plain(
        {
            **order._mapping,
            "lines": [dict(row._mapping) for row in lines],
            "invoices": [dict(row._mapping) for row in invoices],
        }
    )


# --- Three-way match -----------------------------------------------------------


def three_way_match(connection: Connection, arguments: InvoiceId) -> dict:
    """Compare the invoice with what was ordered and what was received."""
    invoice = _invoice_row(connection, arguments.invoice_id)
    issues: list[dict] = []

    if invoice["purchase_order_id"] is None:
        issues.append({"kind": "no_purchase_order", "detail": "No order to match."})
    lines = connection.execute(
        text(
            "SELECT il.line_number, il.quantity, il.unit_price, "
            "pol.id AS order_line_id, pol.unit_price AS ordered_price, "
            "pol.quantity_received "
            "FROM invoice_lines il LEFT JOIN purchase_order_lines pol "
            "ON pol.id = il.purchase_order_line_id "
            "WHERE il.invoice_id = :id ORDER BY il.line_number"
        ),
        {"id": arguments.invoice_id},
    )
    for line in lines:
        if line.order_line_id is None:
            kind, detail = "line_not_on_order", "This line is on no purchase order."
        elif line.unit_price != line.ordered_price:
            kind = "price_mismatch"
            detail = f"Billed at {line.unit_price}, ordered at {line.ordered_price}."
        elif line.quantity > line.quantity_received:
            kind = "quantity_not_received"
            detail = f"Billed {line.quantity}, received {line.quantity_received}."
        else:
            continue
        issues.append({"kind": kind, "line_number": line.line_number, "detail": detail})

    duplicates = connection.scalars(
        text(
            "SELECT id FROM invoices WHERE vendor_id = :vendor_id "
            "AND invoice_number = :number AND id <> :id ORDER BY id"
        ),
        {
            "vendor_id": invoice["vendor_id"],
            "number": invoice["invoice_number"],
            "id": arguments.invoice_id,
        },
    ).all()
    if duplicates:
        issues.append(
            {
                "kind": "duplicate_invoice",
                "detail": f"Same vendor and invoice number as invoice ids {duplicates}.",
            }
        )
    return {
        "invoice_id": arguments.invoice_id,
        "invoice_number": invoice["invoice_number"],
        "matched": not issues,
        "issues": issues,
    }


# --- Drafts --------------------------------------------------------------------


class HoldDraft(Arguments):
    invoice_id: int = Field(description=INVOICE_ID, json_schema_extra=AS_TEXT)
    reason: Reason = Field(description="Why the invoice should not be paid yet.")


class VendorStatusDraft(Arguments):
    vendor_id: int = Field(description=VENDOR_ID, json_schema_extra=AS_TEXT)
    status: Literal[VENDOR_STATUSES] = Field(
        description="The status the user asked for. blocked when asked to block "
        "the vendor, on_hold when asked to pause it or put it on hold."
    )
    reason: Reason


def _draft(action: Action, summary: str) -> dict:
    return {
        "draft": json.loads(action.model_dump_json()),
        "summary": summary,
        "note": "Nothing has changed. A person must approve this action.",
    }


def draft_payment_approval(connection: Connection, arguments: InvoiceId) -> dict:
    invoice = _invoice_row(connection, arguments.invoice_id)
    balance = invoice["total"] - invoice["paid"]
    if balance <= 0:
        raise ToolError(f"Invoice {arguments.invoice_id} is already paid.")
    if invoice["status"] == "on_hold":
        raise ToolError(f"Invoice {arguments.invoice_id} is on hold.")
    if invoice["vendor_status"] != "active":
        raise ToolError(f"Vendor {invoice['vendor_name']} is not active.")
    match = three_way_match(connection, arguments)
    if not match["matched"]:
        kinds = ", ".join(sorted({issue["kind"] for issue in match["issues"]}))
        raise ToolError(
            f"Invoice {arguments.invoice_id} fails the three-way match ({kinds}). "
            "Payment cannot be proposed. Consider drafting a hold."
        )
    return _draft(
        ApprovePayment(invoice_id=arguments.invoice_id, amount=balance),
        f"Pay {balance} to {invoice['vendor_name']} "
        f"for invoice {invoice['invoice_number']}.",
    )


def draft_invoice_hold(connection: Connection, arguments: HoldDraft) -> dict:
    invoice = _invoice_row(connection, arguments.invoice_id)
    if invoice["status"] in ("paid", "on_hold"):
        raise ToolError(
            f"Invoice {arguments.invoice_id} is already {invoice['status']}."
        )
    return _draft(
        HoldInvoice(invoice_id=arguments.invoice_id, reason=arguments.reason),
        f"Put invoice {invoice['invoice_number']} from {invoice['vendor_name']} "
        f"on hold: {arguments.reason}",
    )


def draft_vendor_status_change(
    connection: Connection, arguments: VendorStatusDraft
) -> dict:
    vendor = connection.execute(
        text("SELECT name, status FROM vendors WHERE id = :id"),
        {"id": arguments.vendor_id},
    ).first()
    if vendor is None:
        raise ToolError(f"There is no vendor with id {arguments.vendor_id}.")
    if vendor.status == arguments.status:
        raise ToolError(f"Vendor {vendor.name} is already {vendor.status}.")
    return _draft(
        SetVendorStatus(**arguments.model_dump()),
        f"Change vendor {vendor.name} from {vendor.status} to {arguments.status}: "
        f"{arguments.reason}",
    )


# --- Reports -------------------------------------------------------------------


class ReportRequest(Arguments):
    kind: ReportKind = Field(
        description="spend: totals and top vendors. ageing: unpaid invoices by how "
        "overdue they are. exceptions: counts of overdue, mismatched and duplicate "
        "invoices."
    )


def report(connection: Connection, arguments: ReportRequest) -> dict:
    return build_report(connection, arguments.kind)


# --- References ----------------------------------------------------------------
#
# People name an invoice by its number and a vendor by its name. A model that
# passes one of those where an id belongs gets the id looked up for it, by code.


def _invoice_id(connection: Connection, number: str) -> int:
    ids = connection.scalars(
        text(
            "SELECT id FROM invoices WHERE upper(invoice_number) = upper(:number) "
            "ORDER BY id"
        ),
        {"number": number},
    ).all()
    if not ids:
        raise ToolError(
            f"There is no invoice with number {number!r}. Invoice numbers look "
            "like INV-08-0005 and invoice ids are whole numbers."
        )
    if len(ids) > 1:
        raise ToolError(
            f"Invoice number {number} is on {MORE_THAN_ONE} invoice: ids {ids}. "
            "Call the tool again with one of these ids."
        )
    return ids[0]


def _vendor_id(connection: Connection, name: str) -> int:
    vendors = connection.execute(
        text(
            "SELECT id, name FROM vendors WHERE lower(name) = lower(:name) "
            "OR (name ILIKE '%' || :name || '%' AND NOT EXISTS ("
            "    SELECT 1 FROM vendors WHERE lower(name) = lower(:name))) "
            "ORDER BY id"
        ),
        {"name": name},
    ).all()
    if not vendors:
        raise ToolError(f"There is no vendor named {name!r}.")
    if len(vendors) > 1:
        found = ", ".join(f"{vendor.name} (id {vendor.id})" for vendor in vendors)
        raise ToolError(f"{name!r} fits {MORE_THAN_ONE} vendor: {found}. Use one id.")
    return vendors[0].id


REFERENCES = {"invoice_id": _invoice_id, "vendor_id": _vendor_id}


def resolve_references(connection: Connection, arguments: dict) -> dict:
    """Replace an invoice number or vendor name given in place of an id."""
    resolved = dict(arguments)
    for key, lookup in REFERENCES.items():
        value = resolved.get(key)
        if isinstance(value, str) and not value.strip().lstrip("#").isdigit():
            resolved[key] = lookup(connection, value.strip())
    return resolved


# --- Toolbox -------------------------------------------------------------------


def _plain(schema: dict) -> dict:
    """A JSON schema without the titles Pydantic adds, which tell a model nothing."""
    kept = {key: value for key, value in schema.items() if key != "title"}
    if "properties" in kept:
        kept["properties"] = {
            name: {key: value for key, value in prop.items() if key != "title"}
            for name, prop in kept["properties"].items()
        }
    return kept


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    arguments: type[Arguments]
    run: Callable[[Connection, Arguments], dict]


TOOLS = [
    Tool(
        "run_sql",
        "Run one read-only PostgreSQL SELECT on the accounts-payable database.\n"
        "Tables:\n"
        f"- vendors(id, name, payment_terms_days, status: {_values(VENDOR_STATUSES)})\n"
        "- purchase_orders(id, po_number like 'PO-0007', vendor_id -> vendors.id, "
        f"order_date, status: {_values(PURCHASE_ORDER_STATUSES)})\n"
        "- purchase_order_lines(id, purchase_order_id -> purchase_orders.id, "
        "line_number, description, quantity, unit_price, quantity_received)\n"
        "- invoices(id, invoice_number like 'INV-08-0005', vendor_id -> vendors.id, "
        "purchase_order_id -> purchase_orders.id, invoice_date, due_date, total, "
        f"status: {_values(INVOICE_STATUSES)})\n"
        "- invoice_lines(id, invoice_id -> invoices.id, purchase_order_line_id -> "
        "purchase_order_lines.id, line_number, description, quantity, unit_price)\n"
        "- payments(id, invoice_id -> invoices.id, paid_on, amount, approval_id)\n"
        f"At most {ROW_LIMIT} rows are returned. Today is {AS_OF.isoformat()}: "
        f"write DATE '{AS_OF.isoformat()}'. CURRENT_DATE is read as that date.",
        RunSql,
        run_sql,
    ),
    Tool(
        "get_invoice",
        "Get one invoice with its vendor, lines, amount paid and balance due.",
        InvoiceId,
        get_invoice,
    ),
    Tool(
        "get_purchase_order",
        "Get one purchase order with its lines, received quantities and invoices.",
        PurchaseOrderNumber,
        get_purchase_order,
    ),
    Tool(
        "three_way_match",
        "Check an invoice against its purchase order and the goods received. "
        "Reports price mismatches, quantities not received and duplicate invoices.",
        InvoiceId,
        three_way_match,
    ),
    Tool(
        "build_report",
        "Build a spend, ageing or exceptions report. Every figure comes with the "
        "query that produced it. Use this for report requests instead of run_sql. "
        "A report gives totals and counts. To list the invoices behind a figure, "
        "use run_sql.",
        ReportRequest,
        report,
    ),
    Tool(
        "draft_payment_approval",
        "Propose paying the balance of an invoice. Changes nothing. Refused when "
        "the invoice fails the three-way match, is on hold or is already paid.",
        InvoiceId,
        draft_payment_approval,
    ),
    Tool(
        "draft_invoice_hold",
        "Propose putting an invoice on hold, with a reason. Changes nothing.",
        HoldDraft,
        draft_invoice_hold,
    ),
    Tool(
        "draft_vendor_status_change",
        "Propose setting a vendor to active, on_hold or blocked. Changes nothing.",
        VendorStatusDraft,
        draft_vendor_status_change,
    ),
]


class Toolbox:
    """Runs tools by name on the read-only engine and never raises to the caller."""

    def __init__(self, readonly: Engine, tools: list[Tool] = TOOLS):
        self.readonly = readonly
        self.tools = {tool.name: tool for tool in tools}

    def specs(self) -> list[dict]:
        """Function definitions in the format chat models expect."""
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": _plain(tool.arguments.model_json_schema()),
                },
            }
            for tool in self.tools.values()
        ]

    def call(self, name: str, arguments: dict) -> dict:
        """The tool's result, or {"error": reason} for the model to read."""
        return self.execute(name, arguments)[1]

    def execute(self, name: str, arguments: dict) -> tuple[dict, dict]:
        """The arguments the tool ran with, after lookups and validation, and its
        result. When the call is refused, the arguments are those received."""
        tool = self.tools.get(name)
        if tool is None:
            return arguments, {
                "error": f"Unknown tool {name!r}. Use one of {sorted(self.tools)}."
            }
        try:
            with self.readonly.connect() as connection:
                connection.execute(text("SET TRANSACTION READ ONLY"))
                connection.execute(
                    text(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}")
                )
                validated = tool.arguments.model_validate(
                    resolve_references(connection, arguments)
                )
                arguments = validated.model_dump(mode="json")
                return arguments, tool.run(connection, validated)
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
                for item in error.errors()
            )
            return arguments, {"error": f"Invalid arguments for {name}: {problems}"}
        except ToolError as error:
            return arguments, {"error": str(error)}
        except DBAPIError as error:
            reason = str(error.orig).strip().splitlines()[0]
            return arguments, {"error": f"The database rejected the query: {reason}"}
