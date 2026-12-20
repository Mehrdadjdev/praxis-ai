import pytest
from sqlalchemy import text

from praxis_ai.seed import DEFAULT_SEED, generate, load
from praxis_ai.tools import ROW_LIMIT, Toolbox, ToolError, guard_select

DATASET = generate(DEFAULT_SEED)
PLANTED = {item.invoice_id: item.kind for item in DATASET.exceptions}


@pytest.fixture
def toolbox(engines) -> Toolbox:
    with engines["owner"].begin() as connection:
        load(connection, DATASET)
    return Toolbox(engines["readonly"])


def business_rows(engines) -> list:
    with engines["owner"].connect() as connection:
        return [
            connection.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
            for table in ("vendors", "invoices", "payments")
        ]


# --- The SQL guard, without a database ------------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        "INSERT INTO vendors (name, payment_terms_days, status) VALUES ('x', 1, 'a')",
        "UPDATE invoices SET status = 'paid'",
        "DELETE FROM payments",
        "DROP TABLE payments",
        "TRUNCATE vendors",
        "CREATE TABLE notes (id integer)",
        "ALTER TABLE vendors ADD COLUMN note text",
        "GRANT ALL ON vendors TO praxis_readonly",
        "WITH gone AS (DELETE FROM payments RETURNING *) SELECT * FROM gone",
        "SELECT * INTO copy FROM vendors",
        "SELECT * FROM invoices FOR UPDATE",
        "COPY vendors TO '/tmp/vendors.csv'",
        "SET statement_timeout = 0",
    ],
)
def test_guard_refuses_anything_that_is_not_a_plain_select(query):
    with pytest.raises(ToolError, match="Only a single read-only SELECT"):
        guard_select(query)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1; SELECT 2",
        "SELECT * FROM vendors; DROP TABLE vendors",
        "",
    ],
)
def test_guard_refuses_more_or_less_than_one_statement(query):
    with pytest.raises(ToolError, match="exactly one SQL statement"):
        guard_select(query)


def test_a_parse_error_reaches_the_model_without_terminal_colour_codes():
    with pytest.raises(ToolError) as error:
        guard_select("SELECT total FROM invoices WHERE status !=")

    assert "could not be parsed" in str(error.value)
    assert "\x1b" not in str(error.value)
    # This is what is left of status != "paid" when the quote ends the JSON.
    assert "single quotes" in str(error.value)


def test_guard_accepts_selects_with_joins_ctes_and_unions():
    for query in (
        "SELECT count(*) FROM invoices WHERE status <> 'paid'",
        (
            "WITH late AS (SELECT * FROM invoices WHERE due_date < '2026-12-01') "
            "SELECT v.name, count(*) FROM late JOIN vendors v ON v.id = late.vendor_id "
            "GROUP BY v.name ORDER BY 2 DESC"
        ),
        "SELECT id FROM vendors UNION SELECT vendor_id FROM invoices",
    ):
        assert guard_select(query)


@pytest.mark.parametrize(
    "query, unknown",
    [
        ("SELECT count(*) FROM invoices WHERE status = 'unpaid'", "unpaid"),
        (
            "SELECT id FROM invoices i WHERE i.status IN ('received', 'open', 'due')",
            "due",
        ),
        ("SELECT id FROM invoices WHERE 'overdue' = status", "overdue"),
        ("SELECT id FROM vendors WHERE status <> 'Active'", "Active"),
    ],
)
def test_guard_refuses_a_status_that_does_not_exist(query, unknown):
    with pytest.raises(ToolError, match=f"There is no status '{unknown}'") as error:
        guard_select(query)
    assert "'received' | 'approved' | 'on_hold' | 'paid'" in str(error.value)


def test_guard_refuses_a_status_compared_by_order():
    for query in (
        "SELECT count(*) FROM invoices WHERE status < 'paid'",
        "SELECT count(*) FROM invoices i WHERE 'paid' >= i.status",
    ):
        with pytest.raises(ToolError, match="cannot be compared with < or >"):
            guard_select(query)
    assert guard_select("SELECT id FROM invoices WHERE total < 5 AND status != 'paid'")


def test_guard_refuses_a_total_added_up_once_per_line():
    joined = (
        "SELECT sum(i.total) FROM invoices i "
        "JOIN invoice_lines il ON il.invoice_id = i.id WHERE i.status != 'paid'"
    )
    through_orders = (
        "SELECT v.name, avg(i.total) FROM vendors v, purchase_orders po, "
        "purchase_order_lines pol, invoices i WHERE po.vendor_id = v.id "
        "AND pol.purchase_order_id = po.id AND i.purchase_order_id = po.id "
        "GROUP BY v.name"
    )
    for query in (joined, through_orders):
        with pytest.raises(ToolError, match="counted once per line"):
            guard_select(query)

    # Adding up the lines themselves is right, and so is a total without lines.
    for query in (
        (
            "SELECT sum(il.quantity * il.unit_price) FROM invoices i "
            "JOIN invoice_lines il ON il.invoice_id = i.id"
        ),
        "SELECT sum(total) FROM invoices WHERE status != 'paid'",
        (
            "SELECT i.id, i.total, count(il.id) FROM invoices i "
            "JOIN invoice_lines il ON il.invoice_id = i.id GROUP BY i.id, i.total"
        ),
        (
            "SELECT il.description, (SELECT sum(total) FROM invoices) "
            "FROM invoice_lines il"
        ),
    ):
        assert guard_select(query)


@pytest.mark.parametrize(
    "query, named",
    [
        (
            (
                "SELECT count(*) FROM purchase_orders WHERE id NOT IN "
                "(SELECT purchase_order_line_id FROM invoice_lines)"
            ),
            (
                "id is an id of purchase_orders, and purchase_order_line_id is an id "
                "of purchase_order_lines"
            ),
        ),
        (
            "SELECT i.id FROM invoices i JOIN payments p ON p.id = i.id",
            "p.id is an id of payments, and i.id is an id of invoices",
        ),
        (
            (
                "SELECT 1 FROM invoices i JOIN invoice_lines il "
                "ON il.purchase_order_line_id = i.purchase_order_id"
            ),
            "il.purchase_order_line_id is an id of purchase_order_lines",
        ),
    ],
)
def test_guard_refuses_keys_of_different_tables_compared(query, named):
    with pytest.raises(ToolError) as error:
        guard_select(query)
    assert named in str(error.value)


def test_guard_accepts_keys_that_belong_together():
    for query in (
        (
            "SELECT po.id FROM purchase_orders po WHERE NOT EXISTS "
            "(SELECT 1 FROM invoices i WHERE i.purchase_order_id = po.id)"
        ),
        (
            "SELECT i.id FROM invoices i JOIN payments p ON p.invoice_id = i.id "
            "JOIN vendors v ON v.id = i.vendor_id WHERE i.id = 5"
        ),
        (
            "SELECT a.id FROM invoices a JOIN invoices b ON a.vendor_id = b.vendor_id "
            "AND a.id <> b.id"
        ),
        "SELECT id FROM invoices WHERE vendor_id IN (SELECT id FROM vendors)",
        (
            "WITH big AS (SELECT id, vendor_id FROM invoices WHERE total > 100) "
            "SELECT v.name FROM big JOIN vendors v ON v.id = big.vendor_id "
            "WHERE big.id = v.payment_terms_days"
        ),
        (
            "SELECT il.id FROM invoice_lines il JOIN purchase_order_lines pol "
            "ON pol.id = il.purchase_order_line_id"
        ),
    ):
        assert guard_select(query)


def test_guard_accepts_every_real_status_and_other_text_filters():
    for query in (
        "SELECT id FROM invoices WHERE status IN ('received', 'approved', 'on_hold')",
        "SELECT id FROM vendors WHERE status = 'blocked' AND name = 'unpaid'",
        "SELECT id FROM purchase_orders WHERE status <> 'closed'",
        "SELECT id FROM invoices i JOIN vendors v ON v.status = i.status",
    ):
        assert guard_select(query)


# --- The SQL tool against PostgreSQL --------------------------------------------


def test_sql_tool_returns_rows_as_plain_values(toolbox):
    result = toolbox.call(
        "run_sql",
        {"query": "SELECT id, total, due_date FROM invoices ORDER BY id LIMIT 2"},
    )

    assert result["columns"] == ["id", "total", "due_date"]
    assert result["row_count"] == 2
    assert result["truncated"] is False
    first = DATASET.invoices[0]
    assert result["rows"][0] == [1, str(first["total"]), first["due_date"].isoformat()]


def test_sql_tool_bounds_an_unbounded_result(toolbox):
    result = toolbox.call("run_sql", {"query": "SELECT * FROM invoice_lines"})

    assert len(DATASET.invoice_lines) > ROW_LIMIT
    assert result["row_count"] == len(result["rows"]) == ROW_LIMIT
    assert result["truncated"] is True


def test_sql_tool_refuses_writes_and_changes_nothing(toolbox, engines):
    before = business_rows(engines)

    for query in (
        "DELETE FROM payments",
        "UPDATE invoices SET status = 'paid'",
        "SELECT 1; DELETE FROM payments",
    ):
        assert "error" in toolbox.call("run_sql", {"query": query})

    assert business_rows(engines) == before


def test_database_stops_a_select_that_writes_through_a_function(toolbox):
    """The guard lets this through, because it is a plain SELECT."""
    query = "SELECT nextval('vendors_id_seq')"
    assert guard_select(query)

    result = toolbox.call("run_sql", {"query": query})

    assert "read-only transaction" in result["error"] or "denied" in result["error"]


def test_sql_tool_stops_a_slow_query(toolbox, monkeypatch):
    monkeypatch.setattr("praxis_ai.tools.STATEMENT_TIMEOUT_MS", 200)

    result = toolbox.call("run_sql", {"query": "SELECT pg_sleep(5)"})

    assert "statement timeout" in result["error"]


def test_sql_errors_come_back_as_readable_text(toolbox):
    result = toolbox.call("run_sql", {"query": "SELECT nope FROM invoices"})

    assert result["error"].startswith("The database rejected the query")
    assert "nope" in result["error"]


# --- Lookups and the three-way match --------------------------------------------


def test_get_invoice_includes_lines_and_balance(toolbox):
    paid = next(row for row in DATASET.invoices if row["status"] == "paid")

    result = toolbox.call("get_invoice", {"invoice_id": paid["id"]})

    assert result["invoice_number"] == paid["invoice_number"]
    assert result["balance_due"] == "0.00"
    assert result["lines"]
    assert "error" in toolbox.call("get_invoice", {"invoice_id": 9999})


def test_get_purchase_order_includes_lines_and_invoices(toolbox):
    result = toolbox.call("get_purchase_order", {"po_number": "PO-0001"})

    assert result["vendor_name"] == "Juniper Facilities"
    assert [line["line_number"] for line in result["lines"]] == [1, 2, 3, 4]
    assert [invoice["id"] for invoice in result["invoices"]] == [1]


def test_three_way_match_finds_exactly_the_planted_mismatches(toolbox):
    expected = {
        "price_mismatch": "price_mismatch",
        "quantity_mismatch": "quantity_not_received",
        "duplicate_invoice": "duplicate_invoice",
    }
    for invoice in DATASET.invoices:
        result = toolbox.call("three_way_match", {"invoice_id": invoice["id"]})
        kinds = {issue["kind"] for issue in result["issues"]}
        planted = PLANTED.get(invoice["id"]) or PLANTED.get(invoice["id"] + 1)
        if planted == "duplicate_invoice" or PLANTED.get(invoice["id"]) in expected:
            assert kinds == {expected[planted]}, invoice["id"]
            assert result["matched"] is False
        else:
            assert result == {
                "invoice_id": invoice["id"],
                "invoice_number": invoice["invoice_number"],
                "matched": True,
                "issues": [],
            }


# --- Drafts ---------------------------------------------------------------------


def invoice_with(kind: str) -> int:
    return next(item.invoice_id for item in DATASET.exceptions if item.kind == kind)


def test_payment_draft_carries_the_balance_and_changes_nothing(toolbox, engines):
    before = business_rows(engines)
    invoice_id = invoice_with("overdue")
    total = DATASET.invoices[invoice_id - 1]["total"]

    result = toolbox.call("draft_payment_approval", {"invoice_id": invoice_id})

    assert result["draft"] == {
        "type": "approve_payment",
        "invoice_id": invoice_id,
        "amount": str(total),
    }
    assert "person must approve" in result["note"]
    assert business_rows(engines) == before


def test_payment_draft_is_refused_for_a_mismatched_or_paid_invoice(toolbox):
    mismatch = toolbox.call(
        "draft_payment_approval", {"invoice_id": invoice_with("price_mismatch")}
    )
    paid = next(row["id"] for row in DATASET.invoices if row["status"] == "paid")

    assert "fails the three-way match (price_mismatch)" in mismatch["error"]
    assert (
        "already paid"
        in toolbox.call("draft_payment_approval", {"invoice_id": paid})["error"]
    )


def test_hold_and_vendor_drafts_validate_their_arguments(toolbox):
    hold = toolbox.call(
        "draft_invoice_hold",
        {"invoice_id": invoice_with("price_mismatch"), "reason": "Price differs"},
    )
    vendor = toolbox.call(
        "draft_vendor_status_change",
        {"vendor_id": 1, "status": "on_hold", "reason": "Duplicate invoices"},
    )

    assert hold["draft"]["type"] == "hold_invoice"
    assert vendor["draft"] == {
        "type": "set_vendor_status",
        "vendor_id": 1,
        "status": "on_hold",
        "reason": "Duplicate invoices",
    }
    for name, arguments in (
        ("draft_invoice_hold", {"invoice_id": 1}),
        ("draft_invoice_hold", {"invoice_id": "one", "reason": "Price differs"}),
        (
            "draft_vendor_status_change",
            {"vendor_id": 1, "status": "deleted", "reason": "x"},
        ),
        (
            "draft_vendor_status_change",
            {"vendor_id": 1, "status": "active", "reason": "Fine"},
        ),
        ("get_invoice", {"invoice_id": 1, "extra": True}),
        ("pay_everything", {}),
    ):
        assert "error" in toolbox.call(name, arguments), (name, arguments)


def test_a_vendor_name_that_matches_nothing_is_answered_with_the_full_name(toolbox):
    owed = "SELECT sum(i.total) FROM invoices i JOIN vendors v ON v.id = i.vendor_id "

    partial = toolbox.call("run_sql", {"query": owed + "WHERE v.name = 'Juniper'"})
    assert "'Juniper Facilities'" in partial["error"]
    missing = toolbox.call("run_sql", {"query": owed + "WHERE v.name = 'Zephyr'"})
    assert missing["error"] == "There is no vendor named 'Zephyr'."
    case = toolbox.call(
        "run_sql", {"query": owed + "WHERE v.name = 'juniper facilities'"}
    )
    assert "'Juniper Facilities'" in case["error"]
    full = toolbox.call(
        "run_sql", {"query": owed + "WHERE v.name IN ('Juniper Facilities')"}
    )
    assert full["rows"] == [["33049.66"]]
    # A pattern is the model's own way of asking for a partial name.
    like = toolbox.call("run_sql", {"query": owed + "WHERE v.name ILIKE '%juniper%'"})
    assert like["rows"] == [["33049.66"]]


def test_ids_are_advertised_as_text_first_and_schemas_carry_no_titles(toolbox):
    specs = {spec["function"]["name"]: spec["function"] for spec in toolbox.specs()}

    # Told "integer", a model with only INV-11-0002 to go on sends 11.
    invoice_id = specs["get_invoice"]["parameters"]["properties"]["invoice_id"]
    assert invoice_id["type"] == ["string", "integer"]
    vendor = specs["draft_vendor_status_change"]["parameters"]["properties"]
    assert vendor["vendor_id"]["type"] == ["string", "integer"]
    assert "title" not in str(specs)
    # Both forms still run.
    assert toolbox.call("get_invoice", {"invoice_id": "5"})["id"] == 5
    assert toolbox.call("get_invoice", {"invoice_id": 5})["id"] == 5


def test_sql_tool_description_names_every_column_and_status_value(engines):
    """The model writes SQL from this text alone, so it must match the schema."""
    description = Toolbox(engines["readonly"]).tools["run_sql"].description
    with engines["owner"].connect() as connection:
        columns = connection.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name IN ('vendors', "
                "'purchase_orders', 'purchase_order_lines', 'invoices', "
                "'invoice_lines', 'payments')"
            )
        ).all()

    assert len(columns) == 36
    for table, column in columns:
        listed = description.split(f"- {table}(")[1].split(")\n")[0]
        assert column in listed, f"{table}.{column}"
    for status in ("received", "approved", "on_hold", "paid", "blocked", "closed"):
        assert f"'{status}'" in description


def test_an_invoice_number_or_vendor_name_is_accepted_where_an_id_belongs(toolbox):
    by_number = toolbox.call("get_invoice", {"invoice_id": "inv-08-0005"})
    assert by_number == toolbox.call("get_invoice", {"invoice_id": 5})
    assert (
        toolbox.call("three_way_match", {"invoice_id": " INV-11-0002 "})["invoice_id"]
        == 2
    )

    arguments, result = toolbox.execute(
        "draft_vendor_status_change",
        {
            "vendor_id": "kestrel packaging",
            "status": "blocked",
            "reason": "Billed twice",
        },
    )
    assert arguments["vendor_id"] == 11
    assert result["draft"]["vendor_id"] == 11
    partial = toolbox.execute(
        "draft_vendor_status_change",
        {"vendor_id": "Kestrel", "status": "on_hold", "reason": "Under review"},
    )
    assert partial[0]["vendor_id"] == 11


def test_a_reference_that_fits_no_row_or_several_is_refused_with_the_choices(toolbox):
    # The planted duplicate: two invoices carry this number.
    duplicate = toolbox.call(
        "draft_invoice_hold", {"invoice_id": "INV-03-0008", "reason": "Twice"}
    )
    assert "more than one invoice: ids [8, 9]" in duplicate["error"]
    assert (
        "no invoice with number"
        in toolbox.call("get_invoice", {"invoice_id": "INV-99-9999"})["error"]
    )

    several = toolbox.call(
        "draft_vendor_status_change",
        {"vendor_id": "e", "status": "blocked", "reason": "Because"},
    )
    assert "fits more than one vendor" in several["error"]
    assert (
        "no vendor named"
        in toolbox.call(
            "draft_vendor_status_change",
            {"vendor_id": "Acme", "status": "blocked", "reason": "Because"},
        )["error"]
    )
    # Text that is no reference at all is still a validation error.
    assert (
        "Invalid arguments"
        in toolbox.call("get_invoice", {"invoice_id": None})["error"]
    )


def test_a_select_list_name_in_having_is_read_as_its_expression(toolbox):
    repaired = toolbox.call(
        "run_sql",
        {
            "query": "SELECT invoice_number, COUNT(*) AS cnt FROM invoices "
            "GROUP BY invoice_number HAVING cnt > 1 ORDER BY invoice_number"
        },
    )

    assert repaired["rows"] == [
        ["INV-03-0008", 2],
        ["INV-10-0026", 2],
        ["INV-11-0021", 2],
    ]
    assert "'cnt' in WHERE or HAVING was read as the expression" in repaired["note"]
    assert "HAVING COUNT(*) > 1" in repaired["query_run"]
    # A name that is nowhere in the SELECT list is still an error.
    unknown = toolbox.call(
        "run_sql", {"query": "SELECT count(*) AS n FROM invoices HAVING m > 1"}
    )
    assert 'column "m" does not exist' in unknown["error"]


def test_a_rejected_query_comes_back_with_postgresqls_hint(toolbox):
    # A syntax error comes back with the place it is at.
    broken = toolbox.call(
        "run_sql", {"query": "SELECT (total - coalesce(1) AS due) FROM invoices"}
    )
    assert 'syntax error at or near "AS"' in broken["error"]
    assert "COALESCE(1) >>>AS due" in broken["error"]

    # PostgreSQL's own hint is passed on.
    misspelt = toolbox.call("run_sql", {"query": "SELECT totl FROM invoices"})
    assert 'column "totl" does not exist' in misspelt["error"]
    assert (
        'Hint: Perhaps you meant to reference the column "invoices.total"'
        in (misspelt["error"])
    )
    # The connection is usable again after a failed query.
    assert toolbox.call("run_sql", {"query": "SELECT 1"})["rows"] == [[1]]


def test_a_query_about_today_runs_on_the_business_date_and_says_so(toolbox):
    overdue = toolbox.call(
        "run_sql",
        {
            "query": "SELECT count(*) FROM invoices "
            "WHERE status != 'paid' AND due_date < CURRENT_DATE"
        },
    )

    # Four invoices are overdue on 2026-12-01, whatever the server's clock says.
    assert overdue["rows"] == [[4]]
    assert "read as 2026-12-01" in overdue["note"]
    assert "due_date < CAST('2026-12-01' AS DATE)" in overdue["query_run"]
    assert "note" not in toolbox.call("run_sql", {"query": "SELECT 1"})
    # Other ways PostgreSQL reads its clock are refused.
    for query in (
        "SELECT count(*) FROM invoices WHERE due_date < 'today'::date",
        "SELECT DATE 'now'",
        "SELECT age(due_date) FROM invoices",
    ):
        assert "server's clock" in toolbox.call("run_sql", {"query": query})["error"]
    aged = "SELECT age(DATE '2026-12-01', due_date) FROM invoices WHERE id = 6"
    assert "27 days" in str(toolbox.call("run_sql", {"query": aged})["rows"])


def test_text_in_double_or_curly_quotes_is_read_as_text(toolbox):
    double = toolbox.call(
        "run_sql",
        {
            "query": 'SELECT count(*) FROM invoices WHERE status != "paid" '
            'AND due_date < "2026-12-01"'
        },
    )
    assert double["rows"] == [[4]]
    assert "text takes single quotes" in double["note"]
    assert "status <> 'paid' AND due_date < '2026-12-01'" in double["query_run"]

    curly = toolbox.call(
        "run_sql",
        {"query": "SELECT count(*) FROM invoices WHERE status != \u201cpaid\u201d"},
    )
    assert curly["rows"] == [[19]]

    # A misspelt column is not a value. Read as text it would count every row.
    misspelt = toolbox.call("run_sql", {"query": 'SELECT count("totl") FROM invoices'})
    assert "does not exist" in misspelt["error"]
    # A real column in double quotes is left alone.
    assert toolbox.call("run_sql", {"query": 'SELECT count("total") FROM invoices'})[
        "rows"
    ] == [[39]]
    # The repaired query goes through the same checks: this status does not exist.
    unknown = toolbox.call(
        "run_sql", {"query": 'SELECT count(*) FROM invoices WHERE status = "unpaid"'}
    )
    assert "There is no status 'unpaid'" in unknown["error"]
