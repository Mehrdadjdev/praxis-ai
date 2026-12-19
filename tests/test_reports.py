from decimal import Decimal

import pytest
from sqlalchemy import text

from praxis_ai.seed import AS_OF, DEFAULT_SEED, PLANTED, generate, load
from praxis_ai.tools import Toolbox, ToolError, guard_select

DATASET = generate(DEFAULT_SEED)


@pytest.fixture
def toolbox(engines) -> Toolbox:
    with engines["owner"].begin() as connection:
        load(connection, DATASET)
    return Toolbox(engines["readonly"])


@pytest.mark.parametrize("kind", ["spend", "ageing", "exceptions"])
def test_each_report_figure_matches_its_recorded_query(toolbox, kind):
    report = toolbox.call("build_report", {"kind": kind})

    assert report["as_of"] == AS_OF.isoformat()
    assert len(report["figures"]) >= 4
    for figure in report["figures"]:
        # Run the recorded query again, as written, through the guarded SQL tool.
        rerun = toolbox.call("run_sql", {"query": figure["query"]})
        assert [[str(cell) for cell in row] for row in rerun["rows"]] == [
            [figure["value"]]
        ], figure["label"]


def test_exceptions_report_counts_the_planted_exceptions(toolbox):
    report = toolbox.call("build_report", {"kind": "exceptions"})

    assert [int(figure["value"]) for figure in report["figures"]] == [
        PLANTED["overdue"],
        PLANTED["price_mismatch"],
        PLANTED["quantity_mismatch"],
        PLANTED["duplicate_invoice"],
    ]


def test_reports_use_the_business_date_and_not_the_clock(toolbox, engines):
    """Seen from the server's clock, more invoices are overdue than were planted."""
    unpaid = "NOT EXISTS (SELECT 1 FROM payments p WHERE p.invoice_id = i.id)"
    with engines["readonly"].connect() as connection:
        by_clock = connection.scalar(
            text(
                "SELECT count(*) FROM invoices i "
                f"WHERE i.due_date < DATE '2027-06-01' AND {unpaid}"
            )
        )
    ageing = toolbox.call("build_report", {"kind": "ageing"})["figures"]
    counts = {
        figure["label"]: int(figure["value"])
        for figure in ageing
        if figure["label"].endswith(": invoices")
    }
    total = counts.pop("All overdue: invoices")
    amounts = {
        figure["label"]: Decimal(figure["value"])
        for figure in ageing
        if figure["label"].endswith(": amount")
    }

    assert by_clock > PLANTED["overdue"]
    assert total == PLANTED["overdue"]
    # The total row is the sum of the three overdue rows.
    assert total == sum(n for label, n in counts.items() if "overdue" in label)
    assert amounts.pop("All overdue: amount") == sum(
        amount for label, amount in amounts.items() if "overdue" in label
    )


def test_spend_report_totals_agree_with_the_dataset(toolbox):
    figures = {
        figure["label"]: figure["value"]
        for figure in toolbox.call("build_report", {"kind": "spend"})["figures"]
    }

    assert figures["Total invoiced"] == str(
        sum(row["total"] for row in DATASET.invoices)
    )
    assert figures["Total paid"] == str(sum(row["amount"] for row in DATASET.payments))
    assert len(figures) == 8


@pytest.mark.parametrize(
    "query, rewritten",
    [
        (
            "SELECT count(*) FROM invoices WHERE due_date < CURRENT_DATE",
            "due_date < CAST('2026-12-01' AS DATE)",
        ),
        (
            "SELECT count(*) FROM invoices WHERE due_date < now()",
            "due_date < CAST('2026-12-01' AS TIMESTAMP)",
        ),
        (
            "SELECT * FROM invoices WHERE due_date < CURRENT_TIMESTAMP - interval '30 days'",
            "CAST('2026-12-01' AS TIMESTAMP) - INTERVAL '30 DAYS'",
        ),
    ],
)
def test_sql_guard_reads_today_as_the_business_date(query, rewritten):
    assert AS_OF.isoformat() == "2026-12-01"
    assert rewritten in guard_select(query)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT clock_timestamp()",
        "SELECT LOCALTIMESTAMP",
        "SELECT * FROM invoices WHERE due_date < timeofday()::date",
        "SELECT CURRENT_TIME",
    ],
)
def test_sql_guard_refuses_any_other_clock(query):
    with pytest.raises(ToolError, match=f"Today is {AS_OF.isoformat()}"):
        guard_select(query)
