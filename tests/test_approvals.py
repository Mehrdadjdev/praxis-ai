from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from praxis_ai.approvals import ApprovalError, Decision, apply_decision
from praxis_ai.seed import DEFAULT_SEED, generate
from tests.conftest import tool_call

DATASET = generate(DEFAULT_SEED)
# Invoice 5 is overdue, unpaid and passes the three-way match.
INVOICE = DATASET.invoices[4]
TOTAL = INVOICE["total"]
PAYMENT = {"type": "approve_payment", "invoice_id": 5, "amount": str(TOTAL)}

APPROVE = Decision(decision="approve", reviewer="dana")
REJECT = Decision(decision="reject", reviewer="dana", reason="Wait for the credit note")


def business_rows(engines) -> dict[str, list]:
    with engines["owner"].connect() as connection:
        return {
            table: connection.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
            for table in ("vendors", "invoices", "payments")
        }


def audit(engines) -> list:
    with engines["readonly"].connect() as connection:
        return connection.execute(text("SELECT * FROM audit_log ORDER BY id")).all()


def paused_run(make_agent, *calls) -> dict:
    """Start a run that drafts an action and stops for approval."""
    calls = calls or (tool_call("draft_payment_approval", invoice_id=5),)
    run = make_agent(list(calls)).start("Handle invoices 2, 5, 6 and 9 and vendor 3.")
    assert run["status"] == "awaiting_approval"
    return run


def test_a_drafted_action_pauses_the_run_and_changes_nothing(make_agent, engines):
    before = business_rows(engines)

    run = paused_run(make_agent)

    assert [step["name"] or step["kind"] for step in run["steps"]] == [
        "model",
        "draft_payment_approval",
    ]
    assert len(run["approvals"]) == 1
    approval = run["approvals"][0]
    assert approval["status"] == "pending"
    assert approval["action"] == approval["proposed"] == PAYMENT
    assert approval["step"] == 2
    assert "INV-08-0005" in approval["summary"]
    assert business_rows(engines) == before
    assert audit(engines) == []


def test_a_run_resumes_on_new_connections_and_executes_the_approved_action(
    make_agent, engines
):
    before = business_rows(engines)
    run = paused_run(make_agent)

    # A second agent with new connections, a new graph and a new model object.
    # Only PostgreSQL carries the run from the first to the second.
    restarted = make_agent(["Invoice 5 has been paid."])
    done = restarted.decide(run["approvals"][0]["id"], APPROVE)

    assert done["status"] == "completed"
    assert done["answer"] == "Invoice 5 has been paid."
    assert [step["name"] or step["kind"] for step in done["steps"]] == [
        "model",
        "draft_payment_approval",
        "approve_payment",
        "model",
    ]
    assert done["steps"][2]["kind"] == "approval"
    assert done["steps"][2]["result"]["outcome"] == "executed"
    told = restarted.model.calls[0]["messages"][-1]
    assert told["content"].startswith("[Reviewer decision] A reviewer approved")

    after = business_rows(engines)
    new_payments = after["payments"][len(before["payments"]) :]
    assert [(p.invoice_id, p.amount, p.approval_id) for p in new_payments] == [
        (5, TOTAL, run["approvals"][0]["id"])
    ]
    assert after["invoices"][4].status == "paid"
    assert after["vendors"] == before["vendors"]

    (record,) = audit(engines)
    assert record.requested_by == "agent:scripted"
    assert record.decided_by == "dana"
    assert record.decision == "approved"
    assert record.outcome == "executed"
    assert record.action == PAYMENT


def test_a_rejected_action_never_runs(make_agent, engines):
    before = business_rows(engines)
    run = paused_run(make_agent)

    agent = make_agent(["The payment was rejected, so nothing was paid."])
    done = agent.decide(run["approvals"][0]["id"], REJECT)

    assert done["status"] == "completed"
    assert business_rows(engines) == before
    # The model is told to report and stop, not to try something else.
    told = agent.model.calls[0]["messages"][-1]["content"]
    assert "rejected the action" in told and "no other action" in told
    assert "tell the user the outcome" in told
    (record,) = audit(engines)
    assert (record.decision, record.outcome) == ("rejected", "not_executed")
    assert record.detail == "Wait for the credit note"
    told = agent.model.calls[0]["messages"][-1]["content"]
    assert "rejected the action" in told
    assert "Wait for the credit note" in told


def test_a_rejected_action_cannot_be_proposed_again_in_the_same_run(
    make_agent, engines
):
    before = business_rows(engines)
    run = paused_run(make_agent)
    agent = make_agent(
        [
            # The model ignores the rejection and tries the same action again.
            tool_call("draft_payment_approval", invoice_id=5),
            "The payment was rejected and I cannot propose it again.",
        ]
    )

    done = agent.decide(run["approvals"][0]["id"], REJECT)

    assert done["status"] == "completed"
    assert "already rejected this action" in done["steps"][-2]["result"]["error"]
    assert [approval["status"] for approval in done["approvals"]] == ["rejected"]
    assert business_rows(engines) == before


def test_approving_twice_executes_once(make_agent, engines):
    before = business_rows(engines)
    run = paused_run(make_agent)
    approval_id = run["approvals"][0]["id"]
    agent = make_agent(["Paid."])

    first = agent.decide(approval_id, APPROVE)
    with pytest.raises(ApprovalError, match="already approved"):
        agent.decide(approval_id, APPROVE)
    with pytest.raises(ApprovalError, match="already approved"):
        agent.decide(approval_id, REJECT)
    # Applying the decision again, and resuming again, repeat nothing.
    again = apply_decision(engines["app"], approval_id)
    resumed = agent.resume(run["id"])

    assert again["outcome"] == "executed"
    assert resumed == first
    assert len(business_rows(engines)["payments"]) == len(before["payments"]) + 1
    assert len(audit(engines)) == 1


def test_an_edited_payload_is_what_runs(make_agent, engines):
    run = paused_run(make_agent)
    approval_id = run["approvals"][0]["id"]
    part = {**PAYMENT, "amount": "100.00"}

    done = make_agent(["Part paid."]).decide(
        approval_id,
        Decision(decision="edit", reviewer="dana", reason="Part payment", action=part),
    )

    after = business_rows(engines)
    assert after["payments"][-1].amount == Decimal("100.00")
    # Not paid in full, so the invoice stays open.
    assert after["invoices"][4].status == "received"
    approval = done["approvals"][0]
    assert approval["action"] == part
    assert approval["proposed"] == PAYMENT
    (record,) = audit(engines)
    assert (record.decision, record.outcome) == ("edited", "executed")
    assert record.action == part


@pytest.mark.parametrize(
    "action",
    [
        {**PAYMENT, "invoice_id": 6},
        {"type": "hold_invoice", "invoice_id": 5, "reason": "Changed my mind"},
    ],
)
def test_an_edit_cannot_change_the_action_or_its_target(make_agent, engines, action):
    before = business_rows(engines)
    run = paused_run(make_agent)
    agent = make_agent([])

    with pytest.raises(ApprovalError, match="keep the action type and target"):
        agent.decide(
            run["approvals"][0]["id"],
            Decision(decision="edit", reviewer="dana", action=action),
        )

    assert agent.get_run(run["id"])["approvals"][0]["status"] == "pending"
    assert business_rows(engines) == before


def test_an_undecided_approval_cannot_be_applied_or_resumed(make_agent, engines):
    before = business_rows(engines)
    run = paused_run(make_agent)
    agent = make_agent(["This reply must not be used."])

    with pytest.raises(ApprovalError, match="has not been decided"):
        apply_decision(engines["app"], run["approvals"][0]["id"])
    with pytest.raises(ApprovalError, match="still waiting for a decision"):
        agent.resume(run["id"])

    assert agent.model.calls == []
    assert business_rows(engines) == before
    assert audit(engines) == []


def test_an_approved_action_that_can_no_longer_run_changes_nothing(make_agent, engines):
    run = paused_run(make_agent)
    # While the approval waits, the invoice is paid some other way.
    with engines["owner"].begin() as connection:
        connection.execute(text("UPDATE invoices SET status = 'paid' WHERE id = 5"))
    before = business_rows(engines)

    agent = make_agent(["It could not be paid."])
    done = agent.decide(run["approvals"][0]["id"], APPROVE)

    assert done["status"] == "completed"
    assert business_rows(engines) == before
    (record,) = audit(engines)
    assert (record.decision, record.outcome) == ("approved", "failed")
    assert record.detail == "Invoice 5 is already paid."
    assert "could not be carried out" in agent.model.calls[0]["messages"][-1]["content"]


def test_only_one_action_is_proposed_at_a_time(make_agent):
    both = tool_call("draft_invoice_hold", invoice_id=2, reason="Price differs")
    both["tool_calls"] += tool_call("draft_payment_approval", invoice_id=5)[
        "tool_calls"
    ]

    run = paused_run(make_agent, both)

    assert len(run["approvals"]) == 1
    assert run["approvals"][0]["action"]["type"] == "hold_invoice"
    assert "Not run" in run["steps"][2]["result"]["error"]


def test_no_change_to_business_data_exists_without_a_matching_approval(
    make_agent, engines
):
    """Run every kind of action, with one rejection, then account for each
    changed row by an executed audit record with the same payload."""
    before = business_rows(engines)
    flows = [
        (tool_call("draft_payment_approval", invoice_id=5), APPROVE),
        (tool_call("draft_payment_approval", invoice_id=6), REJECT),
        (
            tool_call("draft_invoice_hold", invoice_id=2, reason="Price differs"),
            APPROVE,
        ),
        (
            tool_call(
                "draft_vendor_status_change",
                vendor_id=3,
                status="blocked",
                reason="Duplicate invoices",
            ),
            APPROVE,
        ),
        (tool_call("draft_invoice_hold", invoice_id=9, reason="Duplicate"), REJECT),
    ]
    for call, decision in flows:
        run = paused_run(make_agent, call)
        make_agent(["Done."]).decide(run["approvals"][0]["id"], decision)

    after = business_rows(engines)
    executed = [r.action for r in audit(engines) if r.outcome == "executed"]
    assert len(audit(engines)) == 5
    assert len(executed) == 3

    changes = []
    for payment in after["payments"][len(before["payments"]) :]:
        changes.append(
            {
                "type": "approve_payment",
                "invoice_id": payment.invoice_id,
                "amount": str(payment.amount),
            }
        )
        with engines["readonly"].connect() as connection:
            approval = connection.execute(
                text("SELECT status, action FROM approvals WHERE id = :id"),
                {"id": payment.approval_id},
            ).one()
        assert approval.status == "approved"
        assert approval.action == changes[-1]
    assert after["payments"][: len(before["payments"])] == before["payments"]

    for old, new in zip(before["invoices"], after["invoices"], strict=True):
        if old != new and new.status == "on_hold":
            (action,) = [
                a
                for a in executed
                if a["type"] == "hold_invoice" and a["invoice_id"] == new.id
            ]
            changes.append(action)
        elif old != new:
            # The only other change an action makes: paid in full by a payment.
            assert new.status == "paid"
            assert dict(new._mapping) == {**old._mapping, "status": "paid"}
            assert any(c["invoice_id"] == new.id for c in changes)
    for old, new in zip(before["vendors"], after["vendors"], strict=True):
        if old != new:
            (action,) = [
                a
                for a in executed
                if a["type"] == "set_vendor_status" and a["vendor_id"] == new.id
            ]
            assert dict(new._mapping) == {**old._mapping, "status": action["status"]}
            changes.append(action)

    # Every change is explained by an executed action, and every executed action
    # made exactly one change.
    assert sorted(changes, key=str) == sorted(executed, key=str)


def test_the_application_cannot_rewrite_the_audit_log(make_agent, engines):
    run = paused_run(make_agent)
    make_agent(["Paid."]).decide(run["approvals"][0]["id"], APPROVE)

    for statement in (
        "UPDATE audit_log SET decided_by = 'someone else'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
    ):
        with (
            engines["app"].connect() as connection,
            pytest.raises(ProgrammingError, match="permission denied"),
        ):
            connection.execute(text(statement))

    assert audit(engines)[0].decided_by == "dana"
