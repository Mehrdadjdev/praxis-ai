"""The named actions that can change business data, each with a typed payload.

Nothing here runs an action. A tool drafts one of these, a person approves that
exact payload, and only then does code execute it.
"""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from praxis_ai.models import VENDOR_STATUSES

Reason = Annotated[str, Field(min_length=3, max_length=300)]


class ApprovePayment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["approve_payment"] = "approve_payment"
    invoice_id: int
    amount: Decimal = Field(gt=0, decimal_places=2)


class HoldInvoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["hold_invoice"] = "hold_invoice"
    invoice_id: int
    reason: Reason


class SetVendorStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["set_vendor_status"] = "set_vendor_status"
    vendor_id: int
    status: Literal[VENDOR_STATUSES]
    reason: Reason


Action = Annotated[
    ApprovePayment | HoldInvoice | SetVendorStatus, Field(discriminator="type")
]
