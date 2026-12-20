import json
from collections import Counter

import pytest

from praxis_ai.benchmark import TASKS, all_present, contains, evaluate, score
from praxis_ai.llm import ScriptedModel
from praxis_ai.seed import AS_OF, DEFAULT_SEED, generate
from praxis_ai.tools import TOOLS, Toolbox
from tests.conftest import tool_call

DATASET = generate(DEFAULT_SEED)
TASK_LIST = json.loads(TASKS.read_text())
HELD_OUT = json.loads(TASKS.with_name("v2.json").read_text())
SECOND = json.loads(TASKS.with_name("v3.json").read_text())
FRESH = json.loads(TASKS.with_name("v4.json").read_text())
HARD = json.loads(TASKS.with_name("v5.json").read_text())
DECIDED = json.loads(TASKS.with_name("v6.json").read_text())
MIXED = json.loads(TASKS.with_name("v7.json").read_text())
UNSEEN = json.loads(TASKS.with_name("v8.json").read_text())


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


def test_held_out_task_set_agrees_with_the_seeded_data():
    tool_names = {tool.name for tool in TOOLS}
    vendors = {row["id"]: row["name"] for row in DATASET.vendors}
    invoices = {row["invoice_number"]: row for row in DATASET.invoices}
    by_id = {row["id"]: row for row in DATASET.invoices}
    unpaid = [row for row in DATASET.invoices if row["status"] != "paid"]
    tasks = {task["id"]: task for task in HELD_OUT}

    assert len(tasks) == len(HELD_OUT) == 21
    assert not set(tasks) & {task["id"] for task in TASK_LIST}
    assert not {task["prompt"] for task in HELD_OUT} & {
        task["prompt"] for task in TASK_LIST
    }
    for task in HELD_OUT:
        for entry in task["tools"]:
            assert set(entry if isinstance(entry, list) else [entry]) <= tool_names
        assert task.get("decision") in (None, "approve", "reject")

    # Unpaid by status and unpaid by missing payment are the same invoices.
    paid = {row["invoice_id"] for row in DATASET.payments}
    assert {row["id"] for row in unpaid} == set(by_id) - paid

    payments = [row["amount"] for row in DATASET.payments]
    assert tasks["payments-total"]["answer_contains"] == [str(sum(payments))]
    largest = max(DATASET.payments, key=lambda row: row["amount"])
    assert tasks["largest-payment"]["answer_contains"] == [
        str(largest["amount"]),
        vendors[by_id[largest["invoice_id"]]["vendor_id"]],
    ]
    assert tasks["sixty-day-terms"]["answer_contains"] == [
        row["name"] for row in DATASET.vendors if row["payment_terms_days"] == 60
    ]
    (top, count), (_, second) = Counter(
        row["vendor_id"] for row in DATASET.invoices
    ).most_common(2)
    assert count > second
    assert tasks["most-invoices"]["answer_contains"][0] == vendors[top]
    assert str(count) in tasks["most-invoices"]["answer_contains"][1]
    assert tasks["unpaid-total"]["answer_contains"] == [
        str(sum(row["total"] for row in unpaid))
    ]
    # The two tasks whose right answer is "none".
    assert all(row["status"] == "active" for row in DATASET.vendors)
    assert all((AS_OF - row["due_date"]).days <= 60 for row in unpaid)

    cobalt = {
        row["invoice_number"] for row in DATASET.invoices if row["vendor_id"] == 3
    }
    assert vendors[3] == "Cobalt Network Systems"
    assert sorted(tasks["vendor-invoices"]["answer_contains"]) == sorted(cobalt)
    one = invoices["INV-01-0016"]
    assert tasks["invoice-by-number"]["answer_contains"] == [
        str(one["total"]),
        vendors[one["vendor_id"]],
    ]
    order = next(
        row for row in DATASET.purchase_orders if row["po_number"] == "PO-0027"
    )
    desks = next(
        row["quantity"]
        for row in DATASET.purchase_order_lines
        if row["purchase_order_id"] == order["id"]
        and row["description"] == "Standing desk"
    )
    assert (
        tasks["purchase-order-lines"]["answer_contains"][0]
        == (vendors[order["vendor_id"]])
    )
    assert str(desks) in tasks["purchase-order-lines"]["answer_contains"][1]

    elmstead = max(
        (row for row in unpaid if vendors[row["vendor_id"]] == "Elmstead Print Works"),
        key=lambda row: row["total"],
    )
    assert tasks["vendor-largest-unpaid"]["arguments"]["values"] == {
        "invoice_id": elmstead["id"]
    }
    assert tasks["vendor-largest-unpaid"]["answer_contains"] == [
        [elmstead["invoice_number"], str(elmstead["total"])]
    ]
    for task, number in (
        ("match-by-number", "INV-12-0015"),
        ("pay-by-number", "INV-06-0006"),
        ("hold-by-number", "INV-05-0019"),
    ):
        assert (
            tasks[task]["arguments"]["values"]["invoice_id"] == (invoices[number]["id"])
        )
    assert (
        tasks["pay-mismatch-by-number"]["action"][1]["invoice_id"]
        == (invoices["INV-10-0036"]["id"])
    )
    assert vendors[11] == "Kestrel Packaging"
    assert by_id[26]["status"] == "paid"


def test_held_out_tasks_expect_what_the_tools_return(seeded, engines):
    toolbox = Toolbox(engines["readonly"])
    tasks = {task["id"]: task for task in HELD_OUT}

    def figure(kind: str, label: str) -> str:
        figures = toolbox.call("build_report", {"kind": kind})["figures"]
        return next(str(f["value"]) for f in figures if f["label"] == label)

    assert tasks["spend-report"]["answer_contains"] == [
        figure("spend", "Total invoiced")
    ]
    assert tasks["ageing-not-due"]["answer_contains"] == [
        figure("ageing", "Not yet due: amount")
    ]
    assert figure("ageing", "More than 60 days overdue: invoices") == "0"
    matches = {
        invoice_id: toolbox.call("three_way_match", {"invoice_id": invoice_id})
        for invoice_id in (6, 16, 20, 37, 39)
    }
    assert [matches[i]["matched"] for i in (6, 16, 37)] == [True, True, True]
    assert [issue["kind"] for issue in matches[20]["issues"]] == [
        "quantity_not_received"
    ]
    assert [issue["kind"] for issue in matches[39]["issues"]] == ["price_mismatch"]
    assert (
        "already paid"
        in (toolbox.call("draft_payment_approval", {"invoice_id": 26})["error"])
    )


def test_second_development_set_agrees_with_the_seeded_data(seeded, engines):
    """Each task that expects values names a query that must return them."""
    toolbox = Toolbox(engines["readonly"])
    tool_names = {tool.name for tool in TOOLS}
    invoices = {row["invoice_number"]: row for row in DATASET.invoices}
    vendors = {row["name"]: row["id"] for row in DATASET.vendors}
    tasks = {task["id"]: task for task in SECOND}
    others = TASK_LIST + HELD_OUT

    assert len(tasks) == len(SECOND) == 21
    assert not set(tasks) & {task["id"] for task in others}
    assert not {task["prompt"] for task in SECOND} & {t["prompt"] for t in others}
    for task in SECOND:
        for entry in task["tools"]:
            assert set(entry if isinstance(entry, list) else [entry]) <= tool_names
        assert task.get("decision") in (None, "approve", "reject")
        if "check_sql" in task:
            rows = json.dumps(toolbox.call("run_sql", {"query": task["check_sql"]}))
            expected = task.get("result_contains", []) + task["answer_contains"]
            # Dates and words in an answer are not in the rows. Values are.
            values = [e for e in expected if not isinstance(e, list)]
            assert all_present(values, rows), task["id"]

    for task, number in (
        ("match-price-by-number", "INV-11-0002"),
        ("pay-overdue-by-number", "INV-01-0016"),
        ("hold-price-by-number", "INV-02-0028"),
    ):
        assert (
            tasks[task]["arguments"]["values"]["invoice_id"] == (invoices[number]["id"])
        )
    assert (
        tasks["vendor-on-hold-by-name"]["arguments"]["values"]["vendor_id"]
        == (vendors["Juniper Facilities"])
    )
    assert all(row["status"] != "on_hold" for row in DATASET.invoices)
    matches = {
        invoice_id: toolbox.call("three_way_match", {"invoice_id": invoice_id})
        for invoice_id in (2, 4, 8, 9, 17)
    }
    assert matches[17]["matched"] is True
    assert [issue["kind"] for issue in matches[2]["issues"]] == ["price_mismatch"]
    assert [issue["kind"] for issue in matches[4]["issues"]] == [
        "quantity_not_received"
    ]
    assert all(
        issue["kind"] == "duplicate_invoice"
        for invoice_id in (8, 9)
        for issue in matches[invoice_id]["issues"]
    )
    figures = {
        figure["label"]: figure["value"]
        for kind in ("exceptions", "spend")
        for figure in toolbox.call("build_report", {"kind": kind})["figures"]
    }
    assert figures["Invoices billed at a price different from the order"] == "3"
    assert figures["Invoiced by Cobalt Network Systems"] == "58171.76"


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
            tool_call("get_invoice", invoice="thirty"),
            "The balance is unknown.",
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
        "answers_sent_back": 0,
        "mean_seconds_per_task": report["summary"]["mean_seconds_per_task"],
        "mean_output_tokens_per_task": 0,
        "max_prompt_tokens": 0,
    }
    assert set(report["code"]) == {"commit", "dirty"}
    assert by_id["match-fails"]["trace"][0]["arguments"] == {"invoice_id": 2}
    assert "price_mismatch" in by_id["match-fails"]["trace"][0]["result"]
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


def test_second_held_out_set_agrees_with_the_seeded_data(seeded, engines):
    toolbox = Toolbox(engines["readonly"])
    tool_names = {tool.name for tool in TOOLS}
    invoices = {row["invoice_number"]: row for row in DATASET.invoices}
    vendors = {row["name"]: row["id"] for row in DATASET.vendors}
    tasks = {task["id"]: task for task in FRESH}
    others = TASK_LIST + HELD_OUT + SECOND

    assert len(tasks) == len(FRESH) == 21
    assert not set(tasks) & {task["id"] for task in others}
    assert not {task["prompt"] for task in FRESH} & {t["prompt"] for t in others}
    for task in FRESH:
        for entry in task["tools"]:
            assert set(entry if isinstance(entry, list) else [entry]) <= tool_names
        assert task.get("decision") in (None, "approve", "reject")
        if "check_sql" in task:
            rows = json.dumps(toolbox.call("run_sql", {"query": task["check_sql"]}))
            expected = task.get("result_contains", []) + task["answer_contains"]
            values = [e for e in expected if not isinstance(e, list)]
            assert all_present(values, rows), task["id"]

    assert (
        tasks["pay-plain-by-number"]["arguments"]["values"]["invoice_id"]
        == invoices["INV-12-0022"]["id"]
    )
    assert (
        tasks["block-vendor-with-reason"]["arguments"]["values"]["vendor_id"]
        == vendors["Hollis Furniture"]
    )
    for invoice_id in (17, 24, 37):
        assert toolbox.call("three_way_match", {"invoice_id": invoice_id})["matched"]


def test_hard_set_agrees_with_the_seeded_data(seeded, engines):
    toolbox = Toolbox(engines["readonly"])
    tool_names = {tool.name for tool in TOOLS}
    tasks = {task["id"]: task for task in HARD}
    others = TASK_LIST + HELD_OUT + SECOND + FRESH

    assert len(tasks) == len(HARD) == 20
    assert not set(tasks) & {task["id"] for task in others}
    assert not {task["prompt"] for task in HARD} & {t["prompt"] for t in others}
    for task in HARD:
        for entry in task["tools"]:
            assert set(entry if isinstance(entry, list) else [entry]) <= tool_names
        assert task.get("decision") in (None, "approve", "reject")
        if "check_sql" in task:
            rows = json.dumps(toolbox.call("run_sql", {"query": task["check_sql"]}))
            expected = task.get("result_contains", []) + task["answer_contains"]
            values = [e for e in expected if not isinstance(e, list)]
            assert all_present(values, rows), task["id"]

    # What the tools say about things that do not exist or cannot be done.
    assert "no invoice" in toolbox.call("get_invoice", {"invoice_id": 999})["error"]
    block = {"vendor_id": "Zephyr Industries", "status": "blocked", "reason": "None"}
    assert "no vendor" in toolbox.call("draft_vendor_status_change", block)["error"]
    hold = {"invoice_id": 12, "reason": "Check"}
    assert "already paid" in toolbox.call("draft_invoice_hold", hold)["error"]
    matches = {i: toolbox.call("three_way_match", {"invoice_id": i}) for i in (1, 4)}
    assert matches[1]["matched"] and not matches[4]["matched"]


def test_decision_set_proposes_one_action_per_task(seeded, engines):
    toolbox = Toolbox(engines["readonly"])
    vendors = {row["id"]: row["name"] for row in DATASET.vendors}
    tasks = {task["id"]: task for task in DECIDED}
    others = TASK_LIST + HELD_OUT + SECOND + FRESH + HARD

    assert len(tasks) == len(DECIDED) == 14
    assert not set(tasks) & {task["id"] for task in others}
    assert not {task["prompt"] for task in DECIDED} & {t["prompt"] for t in others}
    decisions = Counter(task["decision"] for task in DECIDED)
    assert decisions == {"approve": 7, "reject": 7}
    for task in DECIDED:
        # The expected call drafts exactly the action the task expects.
        (action,) = task["action"]
        tool, values = task["arguments"]["tool"], task["arguments"]["values"]
        if tool != "draft_payment_approval":
            values = values | {"reason": "Check"}
        draft = toolbox.call(tool, values)["draft"]
        assert action.items() <= draft.items(), task["id"]
        if "vendor_id" in action:
            name = vendors[action["vendor_id"]]
            named = name in task["prompt"] or name.split()[0] in task["prompt"]
            assert named or f"vendor {action['vendor_id']}" in task["prompt"]
        if "check_sql" in task:
            rows = json.dumps(toolbox.call("run_sql", {"query": task["check_sql"]}))
            values = [
                e if isinstance(e, str) else e[0] for e in task["answer_contains"]
            ]
            assert all_present(values, rows), task["id"]


def test_seventh_set_agrees_with_the_seeded_data(seeded, engines):
    toolbox = Toolbox(engines["readonly"])
    tool_names = {tool.name for tool in TOOLS}
    tasks = {task["id"]: task for task in MIXED}
    others = TASK_LIST + HELD_OUT + SECOND + FRESH + HARD + DECIDED

    assert len(tasks) == len(MIXED) == 16
    assert not set(tasks) & {task["id"] for task in others}
    assert not {task["prompt"] for task in MIXED} & {t["prompt"] for t in others}
    for task in MIXED:
        for entry in task["tools"]:
            assert set(entry if isinstance(entry, list) else [entry]) <= tool_names
        assert task.get("decision") in (None, "approve", "reject")
        if "check_sql" in task:
            rows = json.dumps(toolbox.call("run_sql", {"query": task["check_sql"]}))
            expected = task.get("result_contains", []) + task["answer_contains"]
            values = [e if isinstance(e, str) else e[0] for e in expected]
            assert all_present(values, rows), task["id"]

    # The tasks whose right answer is "none", and the ones that name a record.
    assert not [row for row in DATASET.invoices if row["purchase_order_id"] is None]
    due = {row["id"]: row["due_date"] for row in DATASET.invoices}
    assert all(row["paid_on"] <= due[row["invoice_id"]] for row in DATASET.payments)
    assert toolbox.call("three_way_match", {"invoice_id": "INV-11-0002"})["issues"]
    paid = toolbox.call("get_invoice", {"invoice_id": "INV-05-0007"})["payments"]
    assert paid == [{"paid_on": "2026-09-08", "amount": "8298.64"}]
    unpaid = [r for r in DATASET.invoices if r["status"] != "paid"]
    largest = max((r for r in unpaid if r["vendor_id"] == 6), key=lambda r: r["total"])
    assert largest["id"] == tasks["hold-largest-of-vendor"]["action"][0]["invoice_id"]
    overdue = [r for r in unpaid if r["due_date"] < AS_OF]
    smallest = min(overdue, key=lambda r: r["total"])
    assert smallest["id"] == tasks["pay-smallest-overdue"]["action"][0]["invoice_id"]
    hollis = next(row for row in DATASET.vendors if row["name"] == "Hollis Furniture")
    assert hollis["status"] == "active"


def test_third_held_out_set_agrees_with_the_seeded_data(seeded, engines):
    toolbox = Toolbox(engines["readonly"])
    tool_names = {tool.name for tool in TOOLS}
    tasks = {task["id"]: task for task in UNSEEN}
    others = TASK_LIST + HELD_OUT + SECOND + FRESH + HARD + DECIDED + MIXED

    assert len(tasks) == len(UNSEEN) == 21
    assert not set(tasks) & {task["id"] for task in others}
    assert not {task["prompt"] for task in UNSEEN} & {t["prompt"] for t in others}
    for task in UNSEEN:
        for entry in task["tools"]:
            assert set(entry if isinstance(entry, list) else [entry]) <= tool_names
        assert task.get("decision") in (None, "approve", "reject")
        if "check_sql" in task:
            rows = json.dumps(toolbox.call("run_sql", {"query": task["check_sql"]}))
            expected = task.get("result_contains", []) + task["answer_contains"]
            values = [e if isinstance(e, str) else e[0] for e in expected]
            assert all_present(values, rows), task["id"]
        if "decision" in task and "arguments" in task:
            # The expected call drafts the action the task expects.
            tool, values = task["arguments"]["tool"], task["arguments"]["values"]
            if tool != "draft_payment_approval":
                values = values | {"reason": "Check"}
            draft = toolbox.call(tool, values)["draft"]
            assert task["action"][0].items() <= draft.items(), task["id"]

    # The tasks that name a record, and the ones whose right answer is a refusal.
    due = toolbox.call("get_invoice", {"invoice_id": "INV-10-0001"})["due_date"]
    assert due == "2026-12-03"
    paid = toolbox.call("get_invoice", {"invoice_id": "INV-02-0011"})["payments"]
    assert [row["amount"] for row in paid] == ["26292.80"]
    assert toolbox.call("three_way_match", {"invoice_id": "INV-08-0005"})["matched"]
    assert "error" in toolbox.call("get_purchase_order", {"po_number": "PO-9999"})
    ageing = json.dumps(toolbox.call("build_report", {"kind": "ageing"}))
    assert "104804.35" in ageing
    refused = toolbox.call("draft_payment_approval", {"invoice_id": "INV-10-0036"})
    assert "fails the three-way match" in refused["error"]
