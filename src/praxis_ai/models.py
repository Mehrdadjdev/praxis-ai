from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

VENDOR_STATUSES = ("active", "on_hold", "blocked")
PURCHASE_ORDER_STATUSES = ("open", "closed")
INVOICE_STATUSES = ("received", "approved", "on_hold", "paid")
APPROVAL_STATUSES = ("pending", "approved", "rejected")
RUN_STATUSES = (
    "running",
    "awaiting_approval",
    "completed",
    "budget_exhausted",
    "failed",
)


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Vendor(Base):
    __tablename__ = "vendors"
    __table_args__ = (CheckConstraint(_one_of("status", VENDOR_STATUSES), "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    payment_terms_days: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="active")


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        CheckConstraint(_one_of("status", PURCHASE_ORDER_STATUSES), "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    po_number: Mapped[str] = mapped_column(String(30), unique=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    order_date: Mapped[date]
    status: Mapped[str] = mapped_column(String(20), default="open")


class PurchaseOrderLine(Base):
    __tablename__ = "purchase_order_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_orders.id"), index=True
    )
    line_number: Mapped[int]
    description: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # Goods received so far. Together with the order and the invoice this is the
    # third side of the three-way match.
    quantity_received: Mapped[int] = mapped_column(default=0)


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (CheckConstraint(_one_of("status", INVOICE_STATUSES), "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # Not unique on purpose: vendors do send the same invoice twice, and finding
    # those duplicates is part of the agent's work.
    invoice_number: Mapped[str] = mapped_column(String(30), index=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    purchase_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("purchase_orders.id"), index=True
    )
    invoice_date: Mapped[date]
    due_date: Mapped[date]
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(20), default="received")


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    purchase_order_line_id: Mapped[int | None] = mapped_column(
        ForeignKey("purchase_order_lines.id")
    )
    line_number: Mapped[int]
    description: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    paid_on: Mapped[date]
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # The approval that authorised this payment. Empty only for seeded history.
    approval_id: Mapped[int | None] = mapped_column(ForeignKey("approvals.id"))


class InvoiceExtraction(Base):
    """What a model read from one invoice document, after every check passed.

    This is a staging record. It becomes an invoice only through an approved action.
    """

    __tablename__ = "invoice_extractions"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_name: Mapped[str] = mapped_column(String(200))
    source_sha256: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(100))
    attempts: Mapped[int]
    payload: Mapped[dict] = mapped_column(JSONB)
    locations: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Run(Base):
    """One task given to the agent, from the request to its final status."""

    __tablename__ = "runs"
    __table_args__ = (CheckConstraint(_one_of("status", RUN_STATUSES), "status"),)

    # Also the LangGraph thread id, so a run and its checkpoints share one key.
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="running")
    answer: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunStep(Base):
    """One thing the agent did: a model reply, a tool call or an approval.

    Written as it happens, so a run that fails or stops still leaves its steps.
    """

    __tablename__ = "run_steps"
    __table_args__ = (UniqueConstraint("run_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    number: Mapped[int]
    kind: Mapped[str] = mapped_column(String(20))
    name: Mapped[str | None] = mapped_column(String(100))
    arguments: Mapped[dict | None] = mapped_column(JSONB)
    result: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Approval(Base):
    """One action the agent proposed, and what a person decided about it."""

    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint(_one_of("status", APPROVAL_STATUSES), "status"),
        UniqueConstraint("run_id", "step"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    # The run step in which the action was drafted.
    step: Mapped[int]
    # The payload that will run if approved. A reviewer may edit it.
    action: Mapped[dict] = mapped_column(JSONB)
    # The payload exactly as the agent proposed it. Never changed.
    proposed: Mapped[dict] = mapped_column(JSONB)
    summary: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    decided_by: Mapped[str | None] = mapped_column(String(100))
    reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AuditRecord(Base):
    """The outcome of one approval: who asked, who decided, what ran.

    One row per approval. The application role can insert rows and cannot change
    or delete them.
    """

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    approval_id: Mapped[int] = mapped_column(ForeignKey("approvals.id"), unique=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    requested_by: Mapped[str] = mapped_column(String(100))
    decided_by: Mapped[str] = mapped_column(String(100))
    # approved, edited or rejected
    decision: Mapped[str] = mapped_column(String(20))
    action: Mapped[dict] = mapped_column(JSONB)
    # executed, not_executed or failed
    outcome: Mapped[str] = mapped_column(String(20))
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
