"""Convert fixture dicts (in memory or on disk) into engine input records."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ..normalize import _dec, audit_from_dict, event_from_normalized, parse_ts, read_jsonl
from ..reconciliation.types import (
    AnalyticsEvent,
    AuditRecord,
    Campaign,
    Expectation,
    Item,
    LedgerOrder,
    LedgerRefund,
)


@dataclass
class EngineInputs:
    orders: list[LedgerOrder]
    expectations: list[Expectation]
    refunds: list[LedgerRefund]
    analytics: list[AnalyticsEvent]
    audit: list[AuditRecord]


def _items(rows: list[dict]) -> tuple[Item, ...]:
    return tuple(Item(r["product_id"], int(r["quantity"]), _dec(r.get("unit_price"))) for r in rows)


def order_from_dict(d: dict, adv: str) -> LedgerOrder:
    c = d.get("campaign") or {}
    return LedgerOrder(
        advertiser_id=adv, transaction_id=d["transaction_id"], created_at=parse_ts(d["created_at"]),
        subtotal=_dec(d["subtotal"]), tax=_dec(d["tax"]), shipping=_dec(d["shipping"]),  # type: ignore[arg-type]
        currency=d["currency"], status=d["status"], items=_items(d["items"]), session_id=d.get("session_id"),
        campaign=Campaign(c.get("source"), c.get("medium"), c.get("campaign")),
    )


def inputs_from_dicts(adv: str, ledger: dict, analytics: list[dict], audit: list[dict]) -> EngineInputs:
    return EngineInputs(
        orders=[order_from_dict(o, adv) for o in ledger["orders"]],
        expectations=[Expectation(adv, e["transaction_id"], bool(e["consent_eligible"]),
                                  e.get("expected_event", "purchase"), e.get("window_hours"))
                      for e in ledger["expectations"]],
        refunds=[LedgerRefund(adv, r["refund_id"], r["transaction_id"], _dec(r["amount"]),  # type: ignore[arg-type]
                              parse_ts(r["created_at"]), _items(r.get("items") or [])) for r in ledger["refunds"]],
        analytics=[event_from_normalized(a, adv) for a in analytics],
        audit=[audit_from_dict(a, adv) for a in audit],
    )


def inputs_from_dir(root: Path, adv: str, include_late: bool = False) -> EngineInputs:
    ledger = json.loads((root / "ledger" / f"{adv}.json").read_text())
    analytics = list(read_jsonl(root / "analytics" / f"{adv}.jsonl"))
    if include_late:
        analytics += list(read_jsonl(root / "analytics_late" / f"{adv}.jsonl"))
    audit = list(read_jsonl(root / "audit" / f"{adv}.jsonl"))
    return inputs_from_dicts(adv, ledger, analytics, audit)
