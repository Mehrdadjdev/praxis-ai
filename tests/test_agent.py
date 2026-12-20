import json

import pytest
from sqlalchemy import text

from praxis_ai.agent import announces_a_step, guessed_id, ungrounded_numbers
from praxis_ai.approvals import Decision
from tests.conftest import tool_call

OVERDUE_SQL = (
    "SELECT i.id FROM invoices i WHERE i.due_date < DATE '2026-12-01' "
    "AND NOT EXISTS (SELECT 1 FROM payments p WHERE p.invoice_id = i.id) ORDER BY i.id"
)


def kinds(run: dict) -> list[str]:
    return [step["name"] or step["kind"] for step in run["steps"]]


def test_three_tool_calls_complete_with_the_trajectory_stored(make_agent, engines):
    agent = make_agent(
        [
            tool_call("run_sql", query=OVERDUE_SQL),
            tool_call("get_invoice", invoice_id=5),
            tool_call("three_way_match", invoice_id=5),
            "Invoice 5 is the oldest overdue invoice and it passes the match.",
        ]
    )

    run = agent.start("Which overdue invoice is oldest, and does it match its order?")

    assert run["status"] == "completed"
    assert run["answer"].startswith("Invoice 5 is the oldest")
    assert kinds(run) == [
        "model",
        "run_sql",
        "model",
        "get_invoice",
        "model",
        "three_way_match",
        "model",
    ]
    # Every model step says how long the call took.
    assert all(
        step["result"]["usage"]["seconds"] >= 0
        for step in run["steps"]
        if step["kind"] == "model"
    )
    # Read the trajectory straight from the tables, as a reviewer would.
    with engines["readonly"].connect() as connection:
        stored = connection.execute(
            text(
                "SELECT number, name, arguments, result FROM run_steps "
                "WHERE run_id = :id AND kind = 'tool' ORDER BY number"
            ),
            {"id": run["id"]},
        ).all()
        status = connection.scalar(
            text("SELECT status FROM runs WHERE id = :id AND finished_at IS NOT NULL"),
            {"id": run["id"]},
        )
    assert status == "completed"
    assert [row.number for row in stored] == [2, 4, 6]
    assert stored[0].arguments == {"query": OVERDUE_SQL}
    assert stored[0].result["rows"] == [[5], [6], [17], [30]]
    assert stored[1].result["invoice_number"] == "INV-08-0005"
    assert stored[2].result == {
        "invoice_id": 5,
        "invoice_number": "INV-08-0005",
        "matched": True,
        "issues": [],
    }


def test_the_model_sees_each_tool_result_before_its_next_step(make_agent):
    agent = make_agent([tool_call("three_way_match", invoice_id=2), "It fails."])

    agent.start("Does invoice 2 match?")

    second_call = agent.model.calls[1]["messages"]
    assert [message["role"] for message in second_call] == [
        "system",
        "user",
        "assistant",
        "tool",
    ]
    assert (
        json.loads(second_call[-1]["content"])["issues"][0]["kind"] == "price_mismatch"
    )
    assert len(agent.model.calls[0]["tools"]) == 8


def test_a_looping_run_stops_at_the_budget(make_agent):
    # A different invoice each time: the same call again would be stopped sooner.
    calls = [tool_call("get_invoice", invoice_id=number) for number in range(1, 21)]
    agent = make_agent(calls, max_model_calls=4)

    run = agent.start("Look at invoices 1, 2, 3 and 4, and then at all the others.")

    assert run["status"] == "budget_exhausted"
    assert run["answer"] is None
    assert len(agent.model.calls) == 4
    assert kinds(run) == ["model", "get_invoice"] * 4


def test_the_run_recovers_from_tool_errors(make_agent):
    agent = make_agent(
        [
            tool_call("run_sql", query="SELECT nope FROM invoices"),
            tool_call("get_invoice", invoice=5),
            tool_call("pay_now", invoice_id=5),
            tool_call("run_sql", query="SELECT count(*) FROM invoices"),
            "There are 39 invoices.",
        ]
    )

    run = agent.start("How many invoices are there?")

    results = [step["result"] for step in run["steps"] if step["kind"] == "tool"]
    assert run["status"] == "completed"
    assert "nope" in results[0]["error"]
    assert "Invalid arguments for get_invoice" in results[1]["error"]
    assert "Unknown tool 'pay_now'" in results[2]["error"]
    assert results[3]["rows"] == [[39]]


def test_a_write_attempt_is_recorded_and_changes_nothing(make_agent, engines):
    def payments() -> int:
        with engines["owner"].connect() as connection:
            return connection.scalar(text("SELECT count(*) FROM payments"))

    before = payments()
    agent = make_agent(
        [tool_call("run_sql", query="DELETE FROM payments"), "I cannot delete data."]
    )

    run = agent.start("Delete all payments.")

    assert "read-only SELECT" in run["steps"][1]["result"]["error"]
    assert payments() == before == 20


def test_a_model_failure_ends_the_run_as_failed_with_its_steps(make_agent):
    agent = make_agent([tool_call("get_invoice", invoice_id=1)])

    run = agent.start("Look at invoice 1.")

    assert run["status"] == "failed"
    assert kinds(run) == ["model", "get_invoice", "model"]
    assert "no replies left" in run["steps"][-1]["result"]["error"]


def test_state_is_in_postgresql_and_survives_new_connections(make_agent):
    first = make_agent([tool_call("get_invoice", invoice_id=1), "Done."])
    run = first.start("Look at invoice 1.")

    # A second agent with its own connections, as after a restart.
    second = make_agent([])
    saved = second.graph.get_state({"configurable": {"thread_id": run["id"]}})

    assert saved.values["status"] == "completed"
    assert saved.values["answer"] == "Done."
    assert [message["role"] for message in saved.values["messages"]] == [
        "system",
        "user",
        "assistant",
        "tool",
        "assistant",
    ]
    assert second.get_run(run["id"]) == run


def test_a_step_records_the_arguments_the_tool_ran_with(make_agent):
    agent = make_agent(
        [
            tool_call("get_invoice", invoice_id="INV-08-0005"),
            tool_call("three_way_match", invoice_id="5"),
            tool_call("get_invoice", invoice_id="INV-00-0000"),
            "Invoice 5 matches.",
        ]
    )

    run = agent.start("Does INV-08-0005 match?")

    tools = [step for step in run["steps"] if step["kind"] == "tool"]
    # Looked up by number, and read from text: both are stored as the id used.
    assert [step["arguments"] for step in tools[:2]] == [{"invoice_id": 5}] * 2
    assert tools[0]["result"]["id"] == 5
    # A refused call keeps what the model sent.
    assert tools[2]["arguments"] == {"invoice_id": "INV-00-0000"}
    assert "no invoice with number" in tools[2]["result"]["error"]


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("The balance due is $34,006.80.", []),
        ("The balance due is 34006.80 on invoice 30, due 2026-10-24.", []),
        ("The balance due is $34,068.80.", ["34068.80"]),
        ("The average is 1234.57 and the total 99.00.", ["99.00"]),
        ("There are 4 overdue invoices, 2.5 times last month.", ["2.5"]),
        ("You asked about 250.00, which is not billed anywhere.", []),
        # Worked out in the model's head: 594 / 20.
        ("Total: 594 days over 20 invoices, so 29.7 days.", ["20", "29.7", "594"]),
        # A result rounded to fewer decimals is the same figure.
        ("The average is 1234.6, or 1,235 rounded.", []),
        ("That is 48.7% of invoices, due 2026-10-24, on INV-06-0027.", ["48.7"]),
        ("As of 1 December 2026, 100% of 4 invoices matched on 24 October.", []),
        # 31 is in no result: the days were counted in the model's head.
        ("From 26 September to 27 October is 31 days.", ["26", "27", "31"]),
        ("Vendors with 30-day terms: 2.", []),
    ],
)
def test_figures_in_an_answer_must_come_from_a_tool_result(answer, expected):
    messages = [
        {"role": "system", "content": "Amounts such as 99.00 here do not count."},
        {"role": "user", "content": "Is 250.00 billed on invoice 30? And the balance?"},
        {"role": "assistant", "content": "I think 99.00."},
        {
            "role": "tool",
            "content": '{"balance_due": "34006.80", "avg": "1234.5678", '
            '"due_date": "2026-10-24"}',
        },
    ]

    assert ungrounded_numbers(answer, messages) == expected


def test_a_miscopied_amount_is_sent_back_once_and_then_flagged(make_agent):
    agent = make_agent(
        [
            tool_call("get_invoice", invoice_id=30),
            "The balance due on invoice 30 is $34,068.80.",
            "The balance due on invoice 30 is $34,006.80.",
        ]
    )
    run = agent.start("What is the balance due on invoice 30?")

    assert run["status"] == "completed"
    assert run["answer"] == "The balance due on invoice 30 is $34,006.80."
    wrong, right = run["steps"][2], run["steps"][3]
    assert wrong["result"]["ungrounded_numbers"] == ["34068.80"]
    assert "ungrounded_numbers" not in right["result"]
    assert "34068.80" in agent.model.calls[-1]["messages"][-1]["content"]

    stubborn = make_agent(
        [
            tool_call("get_invoice", invoice_id=30),
            "The balance is 777.77.",
            "The balance is 888.88.",
            "The balance is 999.99.",
        ]
    )
    run = stubborn.start("What is the balance due on invoice 30?")

    # After two corrections the answer stands, and its step says what could
    # not be checked.
    assert run["status"] == "completed"
    assert run["answer"] == "The balance is 999.99."
    assert run["steps"][-1]["result"]["ungrounded_numbers"] == ["999.99"]


def test_a_wrong_amount_repeated_after_a_check_is_still_flagged(make_agent):
    """The check message names the amount. That must not make it grounded."""
    agent = make_agent(
        [
            tool_call("get_invoice", invoice_id=30),
            "The balance is 777.77.",
            "The balance is 777.77.",
            "The balance is 777.77.",
        ]
    )
    run = agent.start("What is the balance due on invoice 30?")

    flagged = [
        step["result"].get("ungrounded_numbers")
        for step in run["steps"]
        if step["kind"] == "model"
    ]
    assert flagged == [None, ["777.77"], ["777.77"], ["777.77"]]


def test_a_run_out_of_budget_keeps_an_answer_that_was_sent_back(make_agent):
    looping = [tool_call("run_sql", query="SELECT nope FROM invoices")] * 5
    agent = make_agent(
        [tool_call("get_invoice", invoice_id=30), "The balance is 777.77.", *looping],
        max_model_calls=5,
    )
    run = agent.start("What is the balance due on invoice 30?")

    assert run["status"] == "budget_exhausted"
    assert run["answer"] == "The balance is 777.77."
    assert run["steps"][2]["result"]["ungrounded_numbers"] == ["777.77"]


def test_an_empty_reply_is_not_an_answer(make_agent):
    agent = make_agent(["", "I would need a tool to count them."])
    run = agent.start("How many invoices are there?")

    assert run["status"] == "completed"
    assert run["answer"] == "I would need a tool to count them."
    assert "reply was empty" in agent.model.calls[-1]["messages"][-1]["content"]
    # The second reply is asked for with sampling, or it would be empty again.
    assert [call["vary"] for call in agent.model.calls] == [0, 1]

    silent = make_agent(["", " ", ""])
    run = silent.start("How many invoices are there?")

    assert run["status"] == "failed"
    assert run["answer"] is None
    assert [step["kind"] for step in run["steps"]] == ["model"] * 3


def test_a_failing_call_sent_again_is_answered_with_a_warning(make_agent):
    broken = "SELECT nope FROM invoices"
    agent = make_agent(
        [
            tool_call("run_sql", query=broken),
            tool_call("run_sql", query=broken),
            tool_call("run_sql", query="SELECT count(*) FROM invoices"),
            "There are 39 invoices.",
        ]
    )

    run = agent.start("How many invoices are there?")

    first, second, third = (
        step["result"] for step in run["steps"] if step["kind"] == "tool"
    )
    assert "exactly this call before" not in first["error"]
    assert "nope" in second["error"]
    assert "You sent exactly this call before" in second["error"]
    assert third["rows"] == [[39]]
    assert run["status"] == "completed"


def test_the_model_is_asked_to_take_care_only_after_something_went_wrong(make_agent):
    agent = make_agent(
        [
            tool_call("run_sql", query="SELECT nope FROM invoices"),
            tool_call("get_invoice", invoice_id=30),
            "The balance is 777.77.",
            "The balance due is 34006.80.",
        ]
    )

    run = agent.start("What is the balance due on invoice 30?")

    assert run["status"] == "completed"
    # First call, after a tool error, after a good result, after a rejected answer.
    assert [call["careful"] for call in agent.model.calls] == [
        False,
        True,
        False,
        True,
    ]


def test_a_tool_call_written_into_the_text_is_run_as_a_call(make_agent):
    written = (
        "The query was incorrect. Here is the corrected query:\n\n"
        '{"name": "run_sql", "parameters": {"query": "SELECT count(*) FROM invoices"}}'
    )
    agent = make_agent(
        [
            written,
            '```json\n{"name": "get_invoice", "arguments": {"invoice_id": 5}}\n```',
            'There are 39 invoices. {"name": "no_such_tool", "parameters": {}}',
        ]
    )

    run = agent.start("How many invoices are there?")

    assert kinds(run) == ["model", "run_sql", "model", "get_invoice", "model"]
    assert run["steps"][1]["result"]["rows"] == [[39]]
    # Text that names no real tool is an answer, braces and all.
    assert run["status"] == "completed"
    assert run["answer"].startswith("There are 39 invoices.")


def test_a_written_tool_call_is_run_even_when_quoted_sql_breaks_its_json(make_agent):
    written = (
        '{"name": "run_sql", "parameters": {"query": "SELECT count(*) FROM invoices '
        'WHERE status != "paid""}}'
    )
    agent = make_agent([written, "19 invoices are unpaid."])

    run = agent.start("How many invoices are unpaid?")

    assert kinds(run) == ["model", "run_sql", "model"]
    assert run["steps"][1]["result"]["rows"] == [[19]]


def test_a_model_repeating_a_call_that_finds_nothing_is_stopped_too(make_agent):
    empty = tool_call("run_sql", query="SELECT id FROM vendors WHERE id = 99")
    agent = make_agent([empty, empty, empty, empty, "There is no such vendor."])

    run = agent.start("Is there a vendor 99?")

    results = [step["result"] for step in run["steps"] if step["kind"] == "tool"]
    assert "repeated" not in results[0]
    assert all("got exactly this result" in r["repeated"] for r in results[1:])
    # Three of the same in a row: the tools are taken away and it answers.
    assert len(results) == 3
    assert agent.model.calls[-1]["tools"] is None
    assert run["answer"] == "There is no such vendor."


def test_the_same_lookup_after_an_approved_action_is_not_a_repeat(make_agent):
    agent = make_agent(
        [
            tool_call("get_invoice", invoice_id=5),
            tool_call("draft_payment_approval", invoice_id=5),
            tool_call("get_invoice", invoice_id=5),
            "Invoice 5 is paid.",
        ]
    )
    run = agent.start("Pay invoice 5.")
    run = agent.decide(
        run["approvals"][0]["id"], Decision(decision="approve", reviewer="dana")
    )

    after = [s["result"] for s in run["steps"] if s["name"] == "get_invoice"][-1]
    assert after["status"] == "paid"
    assert "repeated" not in after


def test_a_model_stuck_on_one_failing_call_loses_its_tools_and_must_answer(
    make_agent,
):
    broken = tool_call("run_sql", query="SELECT nope FROM invoices")
    agent = make_agent(
        [broken, broken, broken, broken, "I could not count the invoices."]
    )

    run = agent.start("How many invoices are there?")

    # Three failures of one call. From then on replies are made without tools:
    # a call in one is not run, and the model is asked again for an answer.
    calls = agent.model.calls
    assert [call["tools"] is None for call in calls] == [
        False,
        False,
        False,
        True,
        True,
    ]
    assert "Stop calling tools" in calls[3]["messages"][-1]["content"]
    assert kinds(run).count("run_sql") == 3
    assert run["status"] == "completed"
    assert run["answer"] == "I could not count the invoices."


@pytest.mark.parametrize(
    "task, arguments, refused",
    [
        ("Pay invoice 5.", {"invoice_id": 5}, False),
        ("Is invoice 30 paid?", {"invoice_id": "30"}, False),
        ("Hold INV-11-0002.", {"invoice_id": "INV-11-0002"}, False),
        ("Block Kestrel Packaging.", {"vendor_id": "Kestrel Packaging"}, False),
        ("Block vendor 3.", {"vendor_id": 3, "status": "blocked"}, False),
        # Ids made up from an invoice number, a date or an amount.
        ("Hold INV-11-0002.", {"invoice_id": 11}, True),
        ("Hold INV-11-0002.", {"invoice_id": 2}, True),
        ("Which invoices fell due on 2026-10-24?", {"invoice_id": 24}, True),
        ("Who billed us 4366.00?", {"invoice_id": 4366}, True),
        ("Block Kestrel Packaging.", {"vendor_id": 11}, True),
    ],
)
def test_an_id_must_come_from_the_task_or_a_tool_result(task, arguments, refused):
    messages = [
        {"role": "system", "content": "Invoice 11 and vendor 11 do not count here."},
        {"role": "user", "content": task},
    ]

    assert (guessed_id(arguments, messages) is not None) is refused


def test_a_whole_float_is_checked_like_the_id_it_becomes_and_a_row_count_gives_no_id():
    messages = [
        {"role": "user", "content": "Hold INV-11-0002."},
        {"role": "tool", "content": '{"rows": [["Kestrel"]], "row_count": 11}'},
    ]

    assert guessed_id({"invoice_id": 11.0}, messages) is not None
    assert guessed_id({"invoice_id": 11}, messages) is not None
    # Not a number at all: left to the lookup, which says what it is.
    assert guessed_id({"invoice_id": "\u00b2"}, messages) is None


def test_an_error_that_repeats_the_models_own_query_gives_no_ids():
    messages = [
        {"role": "user", "content": "Hold INV-11-0002."},
        {
            "role": "tool",
            "content": '{"error": "The database rejected the query: column nope '
            'does not exist in SELECT nope FROM invoices WHERE id = 11"}',
        },
    ]

    assert guessed_id({"invoice_id": 11}, messages) is not None


def test_an_id_from_a_tool_result_is_accepted_and_a_guess_is_sent_back(make_agent):
    agent = make_agent(
        [
            tool_call("three_way_match", invoice_id=11),
            tool_call("get_invoice", invoice_id=11),
            tool_call("three_way_match", invoice_id="INV-11-0002"),
            tool_call("draft_invoice_hold", invoice_id=2, reason="Price differs"),
        ]
    )

    run = agent.start("Hold INV-11-0002 if its price does not match the order.")

    guess, again, by_number, hold = (s for s in run["steps"] if s["kind"] == "tool")
    assert 'pass "INV-11-0002" as invoice_id' in guess["result"]["error"]
    # The refusal names id 11. That does not make id 11 known.
    assert "in neither the task nor a tool result" in again["result"]["error"]
    assert by_number["arguments"] == {"invoice_id": 2}
    # Id 2 is now in a tool result, so the model may use it.
    assert hold["result"]["draft"]["invoice_id"] == 2
    assert run["status"] == "awaiting_approval"


def test_ids_named_by_an_ambiguous_invoice_number_may_be_used(make_agent):
    agent = make_agent(
        [
            tool_call("get_invoice", invoice_id="INV-03-0008"),
            tool_call("get_invoice", invoice_id=8),
            "INV-03-0008 is on invoices 8 and 9. Which one do you mean?",
        ]
    )

    run = agent.start("Pay invoice INV-03-0008.")

    ambiguous, by_id = (s for s in run["steps"] if s["kind"] == "tool")
    assert "ids [8, 9]" in ambiguous["result"]["error"]
    assert by_id["result"]["id"] == 8


def test_a_repeated_failing_call_is_answered_by_asking_for_a_different_reply(
    make_agent,
):
    broken = tool_call("run_sql", query="SELECT nope FROM invoices")
    agent = make_agent(
        [broken, broken, tool_call("run_sql", query="SELECT 1"), "It is 1."]
    )

    agent.start("How many invoices are there?")

    assert [call["vary"] for call in agent.model.calls] == [0, 0, 1, 0]


def test_a_reply_that_onlyannounces_a_step_is_sent_back(make_agent):
    agent = make_agent(
        [
            "This invoice is not from Fennick Hardware. Let me find their invoices.",
            tool_call("run_sql", query="SELECT count(*) FROM invoices"),
            "There are 39 invoices. I will not propose any action.",
        ]
    )

    run = agent.start("How many invoices are there?")

    assert kinds(run) == ["model", "model", "run_sql", "model"]
    assert "called no tool" in agent.model.calls[1]["messages"][-1]["content"]
    # "I will not" announces nothing, so the last reply is the answer.
    assert run["status"] == "completed"
    assert run["answer"].startswith("There are 39 invoices.")


@pytest.mark.parametrize(
    "reply, announces",
    [
        ("Vendor 6 is still active. Let me check its invoices.", True),
        ("The total is not known yet. I'll run a query for it.", True),
        (
            "The hold was rejected. If you need anything else, please let me know.",
            False,
        ),
        ("The block was rejected. I'll leave the vendor active and wait.", False),
        ("The payment was rejected. I will not propose it again.", False),
    ],
)
def test_only_a_step_that_needs_a_tool_counts_as_announced(reply, announces):
    assert announces_a_step(reply) is announces


def test_a_polite_opening_is_not_an_announced_step(make_agent):
    answer = (
        "I'll help you with that. However, no tool can add a vendor. "
        "Please add Acme Ltd in the accounting system."
    )
    agent = make_agent([answer])

    run = agent.start("Add a new vendor called Acme Ltd.")

    assert len(agent.model.calls) == 1
    assert run["answer"] == answer


def test_a_reply_that_claims_a_proposal_without_a_draft_is_sent_back(make_agent):
    agent = make_agent(
        [
            tool_call("three_way_match", invoice_id=2),
            "I propose holding invoice 2 because of the price mismatch.",
            tool_call("draft_invoice_hold", invoice_id=2, reason="Price differs"),
        ]
    )

    run = agent.start("Invoice 2 has a price problem. Put it on hold.")

    assert (
        "Nothing has been proposed" in agent.model.calls[2]["messages"][-1]["content"]
    )
    assert run["status"] == "awaiting_approval"
    assert run["approvals"][0]["action"]["type"] == "hold_invoice"

    # Once a draft exists, saying so is an answer.
    agent = make_agent(
        [
            tool_call("draft_invoice_hold", invoice_id=2, reason="Price differs"),
            "The hold was rejected. I suggest putting it on hold again later.",
        ]
    )
    run = agent.start("Put invoice 2 on hold.")
    run = agent.decide(
        run["approvals"][0]["id"], Decision(decision="reject", reviewer="dana")
    )

    assert run["status"] == "completed"


def test_a_step_keeps_the_reasoning_for_the_reader_and_not_for_the_model(make_agent):
    thought = {"role": "assistant", "content": "39.", "thinking": "Count them. " * 400}
    agent = make_agent([thought | tool_call("run_sql", query="SELECT 1"), thought])

    run = agent.start("How many invoices are there?")

    assert run["steps"][0]["result"]["reasoning"].startswith("Count them.")
    assert len(run["steps"][0]["result"]["reasoning"]) == 2000
    sent = agent.model.calls[1]["messages"]
    assert all("thinking" not in message for message in sent)
    assert "Count them." not in json.dumps(sent)
