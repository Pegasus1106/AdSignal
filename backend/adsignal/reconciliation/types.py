"""Input and output records for the reconciliation engine.

The engine is pure Python and does not depend on the database, so it can run
against PostgreSQL rows, BigQuery extracts, or offline fixtures identically.
All timestamps are timezone-aware UTC.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Literal

AnalyticsSource = Literal["ga4_export", "fixture"]
DeliveryStatus = Literal["sent", "suppressed_duplicate", "blocked_consent"]


class State(str, Enum):
    MATCHED = "MATCHED"
    PENDING_EXPORT = "PENDING_EXPORT"
    CONSENT_EXCLUDED = "CONSENT_EXCLUDED"
    MISSING_AFTER_WINDOW = "MISSING_AFTER_WINDOW"
    VALUE_MISMATCH = "VALUE_MISMATCH"
    CURRENCY_MISMATCH = "CURRENCY_MISMATCH"
    ORPHAN_EVENT = "ORPHAN_EVENT"
    DUPLICATE_EMISSION = "DUPLICATE_EMISSION"


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(frozen=True)
class Campaign:
    source: str | None = None
    medium: str | None = None
    campaign: str | None = None

    def normalized(self) -> tuple[str, str, str]:
        return tuple((v or "").strip().lower() for v in (self.source, self.medium, self.campaign))  # type: ignore[return-value]

    @property
    def is_empty(self) -> bool:
        return not any(self.normalized())


@dataclass(frozen=True)
class Item:
    product_id: str
    quantity: int
    unit_price: Decimal | None


@dataclass(frozen=True)
class LedgerOrder:
    advertiser_id: str
    transaction_id: str
    created_at: datetime
    subtotal: Decimal
    tax: Decimal
    shipping: Decimal
    currency: str
    status: str
    items: tuple[Item, ...]
    session_id: str | None = None
    campaign: Campaign = field(default_factory=Campaign)


@dataclass(frozen=True)
class Expectation:
    advertiser_id: str
    transaction_id: str
    consent_eligible: bool
    expected_event: str = "purchase"
    window_hours: int | None = None


@dataclass(frozen=True)
class LedgerRefund:
    advertiser_id: str
    refund_id: str
    transaction_id: str
    amount: Decimal
    created_at: datetime
    items: tuple[Item, ...] = ()


@dataclass(frozen=True)
class AnalyticsEvent:
    """One normalized analytics observation (from GA4 export or a labeled fixture)."""

    event_id: str
    advertiser_id: str
    event_name: str  # canonical name (see config.CANONICAL_EVENTS)
    event_time: datetime
    source: AnalyticsSource
    transaction_id: str | None = None
    value: Decimal | None = None
    tax: Decimal | None = None
    shipping: Decimal | None = None
    currency: str | None = None
    items: tuple[Item, ...] = ()
    session_id: str | None = None
    campaign: Campaign = field(default_factory=Campaign)


@dataclass(frozen=True)
class AuditRecord:
    """First-party evidence of a browser emission attempt (independent of GA4)."""

    audit_id: str
    advertiser_id: str
    event_name: str
    attempted_at: datetime
    attempt_number: int
    delivery_status: DeliveryStatus
    validation_outcome: Literal["valid", "invalid"]
    transaction_id: str | None = None
    session_id: str | None = None
    validation_errors: tuple[str, ...] = ()


@dataclass
class Finding:
    rule_id: str
    label: str
    severity: Severity
    advertiser_id: str
    transaction_id: str | None
    title: str
    evidence: dict[str, Any]
    expected: dict[str, Any]
    observed: dict[str, Any]
    root_cause_hypothesis: str
    suggested_fix: str
    record_refs: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["severity"] = self.severity.value
        return jsonable(d)


@dataclass
class TransactionResult:
    advertiser_id: str
    transaction_id: str
    state: State
    consent_eligible: bool
    created_at: datetime
    window_closes_at: datetime
    currency: str
    expected_value: Decimal
    observed_value: Decimal | None
    observed_currency: str | None
    ledger_product_revenue: Decimal
    observed_product_revenue: Decimal | None
    analytics_event_ids: list[str]
    finding_labels: list[str]
    linked_orphan_event_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["state"] = self.state.value
        return jsonable(d)


@dataclass
class OrphanResult:
    advertiser_id: str
    event_id: str
    transaction_id: str | None
    event_time: datetime
    value: Decimal | None
    currency: str | None
    session_id: str | None
    linked_transaction_id: str | None
    state: State = State.ORPHAN_EVENT

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["state"] = self.state.value
        return jsonable(d)


@dataclass
class ReconciliationOutput:
    advertiser_id: str
    as_of: datetime
    transactions: list[TransactionResult]
    orphans: list[OrphanResult]
    findings: list[Finding]
    summary: dict[str, Any]


def jsonable(value: Any) -> Any:
    """Convert Decimals/datetimes/enums recursively into JSON-safe values."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value
