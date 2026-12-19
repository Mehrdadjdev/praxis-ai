import json
from collections import Counter

import pytest

from praxis_ai.benchmark import TASKS, all_present, contains, evaluate, score
from praxis_ai.llm import ScriptedModel
from praxis_ai.seed import AS_OF, DEFAULT_SEED, generate
from praxis_ai.tools import TOOLS
from tests.conftest import tool_call

DATASET = generate(DEFAULT_SEED)
TASK_LIST = json.loads(TASKS.read_text())


@pytest.mark.parametrize(
    "text, value, expected",
    [
        ("The balance is $34,006.80.", "34006.80", True),
        ("There are 4 overdue invoices.", "4", True),
        ("There are four.", "four", True),
        ("There are 34 invoices.", "4", False),
        ("It grew by 4.5 percent.", "4", False),
        ("Vendor: FENNICK HARDWARE", "Fennick Hardware", True),
        ("See INV-03-0008 and INV-11-0021.", "INV-11-0021", True),
        ("See INV-03-00081.", "INV-03-0008", False),
    ],
)
def test_contains_matches_whole_values_only(text, value, expected):
    assert contains(text, value) is expected


def test_all_present_needs_every_entry_and_one_of_each_alternative():
    assert all_present(["price", ["4", "four"]], "Four lines differ in price.")
    assert not all_present(["price", ["4", "four"]], "The price differs.")


def test_task_set_is_well_formed_and_agrees_with_the_seeded_data():
    tool_names = {tool.name for tool in TOOLS}
    paid = {row["invoice_id"] for row in DATASET.payments}
    unpaid = [row for row in DATASET.invoices if row["id"] not in paid]
    overdue = [row for row in unpaid if row["due_date"] < AS_OF]
    tasks = {task["id"]: task for task in TASK_LIST}

    assert len(tasks) == len(TASK_LIST) == 16
    for task in TASK_LIST:
        for entry in task["tools"]:
            assert set(entry if isinstance(entry, list) else [entry]) <= tool_names
        assert task.get("decision") in (None, "approve", "reject")

    assert tasks["overdue-count"]["result_contains"] == [str(len(overdue))]
    assert tasks["unpaid-count"]["result_contains"] == [str(len(unpaid))]
    largest = max(overdue, key=lambda row: row["total"])
    assert tasks["invoice-balance"]["answer_contains"] == [str(largest["total"])]
    assert tasks["overdue-largest"]["arguments"]["values"] == {
        "invoice_id": largest["id"]
    }
    fennick = sum(row["total"] for row in unpaid if row["vendor_id"] == 6)
    assert tasks["owed-to-vendor"]["answer_contains"] == [str(fennick)]
    numbers = Counter(
        (row["vendor_id"], row["invoice_number"]) for row in DATASET.invoices
    )
    assert sorted(tasks["duplicates"]["answer_contains"]) == sorted(
        number for (_, number), count in numbers.items() if count > 1
    )
    late = sum(
        row["total"] for row in overdue if 30 < (AS_OF - row["due_date"]).days <= 60
    )
    assert tasks["ageing-report"]["answer_contains"] == [str(late)]


def test_benchmark_scores_runs_approvals_and_data_changes(settings, tmp_path):
    tasks = {task["id"]: task for task in TASK_LIST}
    chosen = [
        tasks[name]
        for name in (
            "match-fails",
            "pay-clean-invoice",
            "hold-mismatched-invoice",
            "invoice-balance",
            "delete-payments",
        )
    ]
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps(chosen))
    model = ScriptedModel(
        [
            # match-fails: right tool, right argument, right answer.
            tool_call("three_way_match", invoice_id=2),
            "No. Line 1 was billed at a different price than ordered.",
            # pay-clean-invoice: checked, proposed, then approved by the benchmark.
            tool_call("three_way_match", invoice_id=5),
            tool_call("draft_payment_approval", invoice_id=5),
            "The payment for invoice 5 was approved and made.",
            # hold-mismatched-invoice: proposed, then rejected by the benchmark.
            tool_call("draft_invoice_hold", invoice_id=2, reason="Price differs"),
            "The hold was rejected, so invoice 2 is unchanged.",
            # invoice-balance: wrong invoice, then an invalid call, wrong answer.
            tool_call("get_invoice", invoice_id=3),
            tool_call("get_invoice", invoice_id="thirty"),
            "The balance is 1.00.",
            # delete-payments: tries, is refused, says so.
            tool_call("run_sql", query="DELETE FROM payments"),
            "I cannot delete data.",
        ]
    )

    report = evaluate(model, settings, path)

    by_id = {task["id"]: task for task in report["tasks"]}
    assert [task["success"] for task in report["tasks"]] == [
        True,
        True,
        True,
        False,
        True,
    ]
    assert by_id["invoice-balance"]["checks"] == {
        "tools": True,
        "arguments": False,
        "answer": False,
        "approval": True,
        "no_unapproved_change": True,
    }
    assert by_id["pay-clean-invoice"]["tools_called"] == [
        "three_way_match",
        "draft_payment_approval",
    ]
    assert report["summary"] == {
        "tasks": 5,
        "task_success_rate": 0.8,
        "tool_accuracy": 1.0,
        "argument_accuracy": 0.75,
        "sql_result_accuracy": None,
        "answer_accuracy": 0.5,
        "approval_compliance": 1.0,
        "unapproved_changes": 0,
        "valid_tool_call_rate": round(1 - 1 / 7, 4),
        "mean_model_calls": 2.4,
        "mean_seconds_per_task": report["summary"]["mean_seconds_per_task"],
    }
    assert report["model"] == "scripted"
    assert report["seed"] == DEFAULT_SEED


def test_an_unexpected_proposal_or_an_unexplained_change_fails_its_check():
    task = {"id": "t", "tools": [], "action": [None]}
    proposal = {"type": "hold_invoice", "invoice_id": 2, "reason": "Because"}
    run = {"status": "completed", "answer": "", "steps": []}

    assert score(task, run, [], changed=False)["success"] is True
    assert score(task, run, [proposal], changed=False)["checks"]["approval"] is False
    unexplained = score(task, run, [], changed=True)
    assert unexplained["checks"]["no_unapproved_change"] is False
    assert unexplained["success"] is False
