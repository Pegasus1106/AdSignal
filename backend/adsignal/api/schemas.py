from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SESSION_PATTERN = r"^[A-Za-z0-9_-]{6,64}$"
CanonicalEvent = Literal["view_item", "add_to_cart", "begin_checkout", "purchase", "refund"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LineIn(_In):
    product_id: str = Field(min_length=1, max_length=64)
    quantity: int = Field(ge=1, le=20)


class CampaignIn(_In):
    source: str | None = Field(default=None, max_length=100)
    medium: str | None = Field(default=None, max_length=100)
    campaign: str | None = Field(default=None, max_length=200)

    @field_validator("source", "medium", "campaign")
    @classmethod
    def _clean(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            return None
        if any(ch in v for ch in "<>\"'\\") or not v.isprintable():
            raise ValueError("campaign values may not contain markup or control characters")
        return v


class OrderIn(_In):
    """No names, emails, addresses, or payment data are accepted. Customers are synthetic."""

    items: list[LineIn] = Field(min_length=1, max_length=20)
    session_id: str = Field(pattern=SESSION_PATTERN)
    analytics_consent: Literal["granted", "denied"]
    campaign: CampaignIn = Field(default_factory=CampaignIn)


class LineOut(BaseModel):
    product_id: str
    name: str
    category: str
    quantity: int
    unit_price: Decimal
    refunded_quantity: int = 0


class OrderOut(BaseModel):
    transaction_id: str
    order_number: str
    advertiser_id: str
    created_at: datetime
    status: str
    currency: str
    subtotal: Decimal
    tax: Decimal
    shipping: Decimal
    total: Decimal
    analytics_value: Decimal
    value_definition: str
    items: list[LineOut]
    analytics_consent: Literal["granted", "denied"]
    campaign: CampaignIn


class RefundIn(_In):
    transaction_id: str = Field(min_length=3, max_length=64)
    items: list[LineIn] = Field(min_length=1, max_length=20)


class RefundOut(BaseModel):
    refund_id: str
    transaction_id: str
    amount: Decimal
    currency: str
    items: list[dict]
    created_at: datetime
    order_status: str


class EventAuditIn(_In):
    event_name: CanonicalEvent
    transaction_id: str | None = Field(default=None, max_length=64)
    session_id: str = Field(pattern=SESSION_PATTERN)
    attempt_number: int = Field(ge=1, le=100)
    delivery_status: Literal["sent", "suppressed_duplicate", "blocked_consent"]
    validation_outcome: Literal["valid", "invalid"]
    validation_errors: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("validation_errors")
    @classmethod
    def _codes(cls, v: list[str]) -> list[str]:
        for code in v:
            if not code.replace("_", "").isalnum() or len(code) > 64:
                raise ValueError("validation error codes must be short snake_case identifiers")
        return v


class EventAuditOut(BaseModel):
    audit_id: str
    attempted_at: datetime


class ValidationRunIn(_In):
    advertiser_id: str
    analytics_source: Literal["ga4_export", "fixture"] = "fixture"
    as_of: datetime | None = None


class FindingPatch(_In):
    resolution_status: Literal["open", "acknowledged", "resolved", "wont_fix"]
    resolution_note: str | None = Field(default=None, max_length=2000)
