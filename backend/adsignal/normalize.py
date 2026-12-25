"""Normalize analytics rows into engine records.

Two inputs are supported, and every record keeps its source label:

* ``ga4_export``: rows from the GA4 BigQuery daily export (``events_YYYYMMDD``),
  extracted as newline-delimited JSON with ``bq extract`` or the SQL in
  ``sql/bigquery/normalize_ga4_events.sql``.
* ``fixture``: synthetic, already-normalized rows from the fixture generator.
  These are never presented as GA4 data.

Field availability in the GA4 export can vary by property and over time.
Verify the paths below against your own export before relying on them.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator

from .config import AdvertiserConfig
from .reconciliation.types import AnalyticsEvent, AuditRecord, Campaign, Item


def _dec(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return None


def parse_ts(v: Any) -> datetime:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if isinstance(v, (int, float)):
        # GA4 export event_timestamp is microseconds since epoch (UTC).
        return datetime.fromtimestamp(v / 1_000_000, tz=timezone.utc)
    s = str(v)
    if s.isdigit():
        return datetime.fromtimestamp(int(s) / 1_000_000, tz=timezone.utc)
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _params(row: dict) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for p in row.get("event_params") or []:
        val = p.get("value") or {}
        for k in ("string_value", "int_value", "double_value", "float_value"):
            if val.get(k) is not None:
                out[p["key"]] = val[k]
                break
    return out


def normalize_ga4_row(row: dict, cfg: AdvertiserConfig) -> AnalyticsEvent | None:
    """Map one GA4 export row to an AnalyticsEvent; returns None for non-ecommerce events."""
    canonical = cfg.measurement.canonical_event(row.get("event_name", ""))
    if canonical is None:
        return None
    params = _params(row)
    ecommerce = row.get("ecommerce") or {}
    items = tuple(
        Item(product_id=str(i.get("item_id")), quantity=int(i.get("quantity") or 0), unit_price=_dec(i.get("price")))
        for i in (row.get("items") or []) if i.get("item_id")
    )
    # Campaign evidence, most specific first:
    # 1. adsignal_campaign_* custom params: the context the site preserved and sent with the event.
    # 2. collected_traffic_source: campaign params GA4 collected on this event (landing URL only).
    # 3. session_traffic_source_last_click: GA4 session attribution (newer exports only).
    # Only (1) can show that the site dropped context it had; (2)/(3) are fallbacks.
    collected = row.get("collected_traffic_source") or {}
    session_campaign = ((row.get("session_traffic_source_last_click") or {}).get("manual_campaign") or {})
    if any(params.get(f"adsignal_campaign_{k}") for k in ("source", "medium", "name")):
        campaign = Campaign(params.get("adsignal_campaign_source"), params.get("adsignal_campaign_medium"),
                            params.get("adsignal_campaign_name"))
    elif collected.get("manual_source") or collected.get("manual_campaign_name"):
        campaign = Campaign(collected.get("manual_source"), collected.get("manual_medium"),
                            collected.get("manual_campaign_name"))
    else:
        campaign = Campaign(session_campaign.get("source"), session_campaign.get("medium"),
                            session_campaign.get("campaign_name"))
    ts = parse_ts(row["event_timestamp"])
    txn = params.get("transaction_id") or ecommerce.get("transaction_id")
    if txn in ("(not set)", ""):
        txn = None
    return AnalyticsEvent(
        event_id=f"ga4:{row.get('user_pseudo_id', 'anon')}:{row['event_timestamp']}:{row.get('event_name')}"
                 f":{row.get('event_bundle_sequence_id', '')}",
        advertiser_id=cfg.advertiser_id,
        event_name=canonical,
        event_time=ts,
        source="ga4_export",
        transaction_id=txn,
        value=_dec(params.get("value")),
        tax=_dec(params.get("tax", ecommerce.get("tax_value"))),
        shipping=_dec(params.get("shipping", ecommerce.get("shipping_value"))),
        currency=params.get("currency") or None,
        items=items,
        session_id=params.get("demo_session_id"),
        campaign=campaign,
    )


def event_from_normalized(d: dict, advertiser_id: str) -> AnalyticsEvent:
    """Build an AnalyticsEvent from an already-normalized dict (fixtures, DB rows)."""
    c = d.get("campaign") or {}
    return AnalyticsEvent(
        event_id=d["event_id"],
        advertiser_id=advertiser_id,
        event_name=d["event_name"],
        event_time=parse_ts(d["event_time"]),
        source=d["source"],
        transaction_id=d.get("transaction_id"),
        value=_dec(d.get("value")),
        tax=_dec(d.get("tax")),
        shipping=_dec(d.get("shipping")),
        currency=d.get("currency"),
        items=tuple(Item(i["product_id"], int(i["quantity"]), _dec(i.get("unit_price"))) for i in d.get("items") or []),
        session_id=d.get("session_id"),
        campaign=Campaign(c.get("source"), c.get("medium"), c.get("campaign")),
    )


def audit_from_dict(d: dict, advertiser_id: str) -> AuditRecord:
    return AuditRecord(
        audit_id=d["audit_id"],
        advertiser_id=advertiser_id,
        event_name=d["event_name"],
        attempted_at=parse_ts(d["attempted_at"]),
        attempt_number=int(d["attempt_number"]),
        delivery_status=d["delivery_status"],
        validation_outcome=d["validation_outcome"],
        transaction_id=d.get("transaction_id"),
        session_id=d.get("session_id"),
        validation_errors=tuple(d.get("validation_errors") or ()),
    )


def read_jsonl(path: Path) -> Iterator[dict]:
    with path.open("r", encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
