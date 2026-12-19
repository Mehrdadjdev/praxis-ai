"""Approval records and the only code that changes business data.

The path of an action:

1. propose: the agent's draft is stored as a pending approval. Nothing changes.
2. decide: a person approves, rejects or edits it. Nothing changes yet.
3. apply_decision: an approved action runs, exactly once, with the payload
   stored in the approval, and an audit record is written.

apply_decision reads the payload from the approval row. It takes nothing from
the model or the workflow state, so what runs is what was approved.
"""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator
from sqlalchemy import Connection, Engine, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as upsert

from praxis_ai.actions import Action, ApprovePayment, HoldInvoice, SetVendorStatus
from praxis_ai.models import Approval, AuditRecord, Invoice, Payment, Run, Vendor
from praxis_ai.seed import AS_OF

ACTION = TypeAdapter(Action)
# What makes two payloads the same action on the same thing.
TARGET_KEYS = ("type", "invoice_id", "vendor_id")


class ApprovalError(Exception):
    """The request does not fit the approval's state."""


class ActionFailed(Exception):
    """An approved action could not run, for example because the invoice was
    paid in the meantime. Nothing is changed."""


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject", "edit"]
    reviewer: str = Field(min_length=1, max_length=100)
    reason: str | None = Field(default=None, max_length=500)
    # Only with "edit": the corrected payload to approve instead.
    action: Action | None = None

    @model_validator(mode="after")
    def edit_carries_an_action(self):
        if (self.decision == "edit") != (self.action is not None):
            raise ValueError("Send an action with edit, and only with edit.")
        return self


def _plain(action: Action) -> dict:
    return json.loads(action.model_dump_json())


def _as_dict(row) -> dict:
    return {
        key: value.isoformat() if hasattr(value, "isoformat") else value
        for key, value in row._mapping.items()
    }


def propose(connection: Connection, run_id: str, step: int, draft: dict) -> int:
    """Store a draft as a pending approval. The same run step is stored once."""
    action = ACTION.validate_python(draft["draft"])
    connection.execute(
        upsert(Approval)
        .values(
            run_id=run_id,
            step=step,
            action=_plain(action),
            proposed=_plain(action),
            summary=draft["summary"],
        )
        .on_conflict_do_nothing(index_elements=["run_id", "step"])
    )
    return connection.scalar(
        select(Approval.id).where(Approval.run_id == run_id, Approval.step == step)
    )


def was_rejected(connection: Connection, run_id: str, draft: dict) -> bool:
    """Whether a reviewer already rejected this action, on this target, in this run."""
    rejected = connection.scalars(
        select(Approval.proposed).where(
            Approval.run_id == run_id, Approval.status == "rejected"
        )
    )
    return any(
        all(old.get(key) == draft.get(key) for key in TARGET_KEYS) for old in rejected
    )


def list_approvals(
    connection: Connection, status: str | None = None, run_id: str | None = None
) -> list[dict]:
    query = select(Approval).order_by(Approval.id)
    if status:
        query = query.where(Approval.status == status)
    if run_id:
        query = query.where(Approval.run_id == run_id)
    return [_as_dict(row) for row in connection.execute(query)]


def decide(app: Engine, approval_id: int, decision: Decision) -> dict:
    """Record a person's decision on a pending approval. Runs nothing."""
    with app.begin() as connection:
        # The row lock makes two simultaneous decisions take turns.
        row = connection.execute(
            select(Approval).where(Approval.id == approval_id).with_for_update()
        ).first()
        if row is None:
            raise LookupError(f"There is no approval {approval_id}.")
        if row.status != "pending":
            raise ApprovalError(f"Approval {approval_id} is already {row.status}.")

        values = {
            "status": "rejected" if decision.decision == "reject" else "approved",
            "decided_by": decision.reviewer,
            "reason": decision.reason,
            "decided_at": func.now(),
        }
        if decision.action is not None:
            edited = _plain(decision.action)
            # An edit may correct an amount, a reason or a status. It may not
            # turn the approval into a different action on a different target.
            same_target = all(
                edited.get(key) == row.proposed.get(key) for key in TARGET_KEYS
            )
            if not same_target:
                raise ApprovalError("An edit must keep the action type and target.")
            values["action"] = edited
        connection.execute(
            update(Approval).where(Approval.id == approval_id).values(**values)
        )
        return _as_dict(
            connection.execute(select(Approval).where(Approval.id == approval_id)).one()
        )


def apply_decision(app: Engine, approval_id: int) -> dict:
    """Carry out a decided approval and write its audit record, exactly once.

    Calling this again returns the first outcome and changes nothing.
    """
    with app.begin() as connection:
        approval = connection.execute(
            select(Approval).where(Approval.id == approval_id).with_for_update()
        ).first()
        if approval is None:
            raise LookupError(f"There is no approval {approval_id}.")
        if approval.status == "pending":
            raise ApprovalError(f"Approval {approval_id} has not been decided.")

        # Holding the row lock, an existing audit record means it already ran.
        done = connection.execute(
            select(AuditRecord).where(AuditRecord.approval_id == approval_id)
        ).first()
        if done is not None:
            return _outcome(done)

        outcome, detail = "not_executed", approval.reason
        if approval.status == "approved":
            try:
                # A savepoint: if the action fails part-way, its changes are undone
                # and the audit record below is still written.
                with connection.begin_nested():
                    action = ACTION.validate_python(approval.action)
                    _execute(connection, action, approval_id)
                outcome, detail = "executed", approval.summary
            except ActionFailed as error:
                outcome, detail = "failed", str(error)

        if approval.status == "rejected":
            decision = "rejected"
        else:
            edited = approval.action != approval.proposed
            decision = "edited" if edited else "approved"
        model = connection.scalar(select(Run.model).where(Run.id == approval.run_id))
        record = connection.execute(
            insert(AuditRecord)
            .values(
                approval_id=approval_id,
                run_id=approval.run_id,
                requested_by=f"agent:{model}",
                decided_by=approval.decided_by,
                decision=decision,
                action=approval.action,
                outcome=outcome,
                detail=detail,
            )
            .returning(AuditRecord)
        ).one()
        return _outcome(record)


def _outcome(record) -> dict:
    return {
        "approval_id": record.approval_id,
        "decision": record.decision,
        "decided_by": record.decided_by,
        "action": record.action,
        "outcome": record.outcome,
        "detail": record.detail,
    }


def _execute(connection: Connection, action: Action, approval_id: int) -> None:
    """Change business data. Called only from apply_decision."""
    if isinstance(action, SetVendorStatus):
        changed = connection.execute(
            update(Vendor)
            .where(Vendor.id == action.vendor_id)
            .values(status=action.status)
        )
        if changed.rowcount != 1:
            raise ActionFailed(f"There is no vendor {action.vendor_id}.")
        return

    invoice = connection.execute(
        select(Invoice).where(Invoice.id == action.invoice_id).with_for_update()
    ).first()
    if invoice is None:
        raise ActionFailed(f"There is no invoice {action.invoice_id}.")
    if invoice.status == "paid":
        raise ActionFailed(f"Invoice {invoice.id} is already paid.")

    if isinstance(action, HoldInvoice):
        connection.execute(
            update(Invoice).where(Invoice.id == invoice.id).values(status="on_hold")
        )
        return

    assert isinstance(action, ApprovePayment)
    if invoice.status == "on_hold":
        raise ActionFailed(f"Invoice {invoice.id} is on hold.")
    paid = connection.scalar(
        text("SELECT coalesce(sum(amount), 0) FROM payments WHERE invoice_id = :id"),
        {"id": invoice.id},
    )
    balance = invoice.total - paid
    if action.amount > balance:
        raise ActionFailed(
            f"Payment of {action.amount} is more than the balance of {balance}."
        )
    connection.execute(
        insert(Payment).values(
            invoice_id=invoice.id,
            paid_on=AS_OF,
            amount=action.amount,
            approval_id=approval_id,
        )
    )
    if action.amount == balance:
        connection.execute(
            update(Invoice).where(Invoice.id == invoice.id).values(status="paid")
        )
