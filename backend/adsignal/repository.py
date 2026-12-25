"""Database <-> engine translation, validation runs, and batch loads.

App-generated data (data_source="app") is reconciled against real GA4 export
rows (source="ga4_export"). Fixture data is reconciled only against fixture
analytics. The two are never mixed in one run.
"""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Iterable, Literal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from .config import AdvertiserConfig
from .db import (
    AnalyticsEventRow,
    EventAudit,
    FindingRow,
    MeasurementExpectation,
    Order,
    OrderItem,
    ReconciliationResultRow,
    Refund,
    ValidationRun,
)
from .fixtures.loader import inputs_from_dir
from .normalize import _dec, parse_ts
from .reconciliation import reconcile
from .reconciliation.types import (
    AnalyticsEvent,
    AuditRecord,
    Campaign,
    Expectation,
    Item,
    LedgerOrder,
    LedgerRefund,
    ReconciliationOutput,
    jsonable,
)

AnalyticsSource = Literal["ga4_export", "fixture"]


def _ledger_source(analytics_source: AnalyticsSource) -> str:
    return "fixture" if analytics_source == "fixture" else "app"


def _items(rows: Iterable[dict]) -> tuple[Item, ...]:
    return tuple(Item(r["product_id"], int(r["quantity"]), _dec(r.get("unit_price"))) for r in rows)


def engine_inputs(session: Session, adv: str, analytics_source: AnalyticsSource) -> dict:
    ledger_src = _ledger_source(analytics_source)
    orders = session.scalars(
        select(Order).where(Order.advertiser_id == adv, Order.data_source == ledger_src)
        .options(selectinload(Order.items))
    ).all()
    ids = {o.transaction_id for o in orders}
    exps = session.scalars(select(MeasurementExpectation).where(MeasurementExpectation.advertiser_id == adv)).all()
    refunds = session.scalars(select(Refund).where(Refund.advertiser_id == adv)).all()
    analytics = session.scalars(select(AnalyticsEventRow).where(
        AnalyticsEventRow.advertiser_id == adv, AnalyticsEventRow.source == analytics_source)).all()
    audit = session.scalars(select(EventAudit).where(
        EventAudit.advertiser_id == adv, EventAudit.data_source == ledger_src)).all()
    return {
        "orders": [LedgerOrder(
            advertiser_id=o.advertiser_id, transaction_id=o.transaction_id, created_at=o.created_at,
            subtotal=o.subtotal, tax=o.tax, shipping=o.shipping, currency=o.currency, status=o.status,
            items=tuple(Item(i.product_id, i.quantity, i.unit_price) for i in o.items),
            session_id=o.session_id, campaign=Campaign(o.utm_source, o.utm_medium, o.utm_campaign),
        ) for o in orders],
        "expectations": [Expectation(e.advertiser_id, e.transaction_id, e.consent_eligible, e.expected_event,
                                     e.window_hours) for e in exps if e.transaction_id in ids],
        "refunds": [LedgerRefund(r.advertiser_id, r.refund_id, r.transaction_id, r.amount, r.created_at,
                                 _items(r.items)) for r in refunds if r.transaction_id in ids],
        "analytics": [AnalyticsEvent(
            event_id=a.event_id, advertiser_id=a.advertiser_id, event_name=a.event_name, event_time=a.event_time,
            source=a.source, transaction_id=a.transaction_id, value=a.value, tax=a.tax, shipping=a.shipping,  # type: ignore[arg-type]
            currency=a.currency, items=_items(a.items), session_id=a.session_id,
            campaign=Campaign(**{k: a.campaign.get(k) for k in ("source", "medium", "campaign")}),
        ) for a in analytics],
        "audit": [AuditRecord(
            audit_id=a.audit_id, advertiser_id=a.advertiser_id, event_name=a.event_name,
            attempted_at=a.attempted_at, attempt_number=a.attempt_number,
            delivery_status=a.delivery_status, validation_outcome=a.validation_outcome,  # type: ignore[arg-type]
            transaction_id=a.transaction_id, session_id=a.session_id,
            validation_errors=tuple(a.validation_errors or ()),
        ) for a in audit],
    }


def run_validation(session: Session, cfg: AdvertiserConfig, analytics_source: AnalyticsSource,
                   as_of: datetime) -> tuple[ValidationRun, ReconciliationOutput]:
    inputs = engine_inputs(session, cfg.advertiser_id, analytics_source)
    out = reconcile(cfg, as_of=as_of, **inputs)
    out.summary["analytics_source"] = analytics_source
    run = ValidationRun(advertiser_id=cfg.advertiser_id, analytics_source=analytics_source, as_of=as_of,
                        config_version=cfg.config_version, summary=out.summary)
    session.add(run)
    session.flush()
    session.add_all([
        ReconciliationResultRow(run_id=run.run_id, advertiser_id=r.advertiser_id, transaction_id=r.transaction_id,
                                state=r.state.value, detail=r.to_dict()) for r in out.transactions
    ] + [
        ReconciliationResultRow(run_id=run.run_id, advertiser_id=o.advertiser_id, transaction_id=o.transaction_id,
                                event_id=o.event_id, state=o.state.value, detail=o.to_dict()) for o in out.orphans
    ])
    session.add_all([FindingRow(run_id=run.run_id, **_finding_cols(f.to_dict())) for f in out.findings])
    session.commit()
    return run, out


def _finding_cols(d: dict) -> dict:
    keys = ("advertiser_id", "rule_id", "label", "severity", "transaction_id", "title", "evidence", "expected",
            "observed", "root_cause_hypothesis", "suggested_fix", "record_refs")
    return {k: d[k] for k in keys}


def latest_run(session: Session, adv: str, analytics_source: str | None = None) -> ValidationRun | None:
    q = select(ValidationRun).where(ValidationRun.advertiser_id == adv)
    if analytics_source:
        q = q.where(ValidationRun.analytics_source == analytics_source)
    return session.scalars(q.order_by(ValidationRun.run_id.desc()).limit(1)).first()


# ---- batch loads ------------------------------------------------------------------

def load_analytics(session: Session, adv: str, events: Iterable[AnalyticsEvent], batch_id: str) -> int:
    """Insert normalized analytics events; re-loading the same batch is idempotent."""
    n = 0
    for ev in events:
        if ev.advertiser_id != adv:
            raise ValueError(f"event {ev.event_id} belongs to {ev.advertiser_id}, not {adv}")
        if session.get(AnalyticsEventRow, ev.event_id) is not None:
            continue
        session.add(AnalyticsEventRow(
            event_id=ev.event_id, advertiser_id=adv, source=ev.source, event_name=ev.event_name,
            event_time=ev.event_time, transaction_id=ev.transaction_id, value=ev.value, tax=ev.tax,
            shipping=ev.shipping, currency=ev.currency,
            items=jsonable([{"product_id": i.product_id, "quantity": i.quantity, "unit_price": i.unit_price}
                            for i in ev.items]),
            session_id=ev.session_id,
            campaign={"source": ev.campaign.source, "medium": ev.campaign.medium, "campaign": ev.campaign.campaign},
            batch_id=batch_id))
        n += 1
    session.commit()
    return n


def clear_fixture_data(session: Session, adv: str) -> None:
    fixture_orders = select(Order.transaction_id).where(Order.advertiser_id == adv, Order.data_source == "fixture")
    for model in (Refund, MeasurementExpectation, OrderItem):
        session.execute(delete(model).where(model.transaction_id.in_(fixture_orders)))
    session.execute(delete(Order).where(Order.advertiser_id == adv, Order.data_source == "fixture"))
    session.execute(delete(EventAudit).where(EventAudit.advertiser_id == adv, EventAudit.data_source == "fixture"))
    session.execute(delete(AnalyticsEventRow).where(AnalyticsEventRow.advertiser_id == adv,
                                                    AnalyticsEventRow.source == "fixture"))
    session.commit()


def import_fixtures(session: Session, root: Path, adv: str, include_late: bool = False) -> dict[str, int]:
    """Load a generated fixture directory (never its _ground_truth) into the database."""
    clear_fixture_data(session, adv)
    inputs = inputs_from_dir(root, adv, include_late=include_late)
    for o in inputs.orders:
        session.add(Order(
            transaction_id=o.transaction_id, advertiser_id=adv, created_at=o.created_at, subtotal=o.subtotal,
            tax=o.tax, shipping=o.shipping, currency=o.currency, status=o.status, session_id=o.session_id,
            utm_source=o.campaign.source, utm_medium=o.campaign.medium, utm_campaign=o.campaign.campaign,
            data_source="fixture",
            items=[OrderItem(product_id=i.product_id, quantity=i.quantity, unit_price=i.unit_price) for i in o.items]))
    session.flush()
    session.add_all([MeasurementExpectation(transaction_id=e.transaction_id, advertiser_id=adv,
                                            consent_eligible=e.consent_eligible, expected_event=e.expected_event,
                                            window_hours=e.window_hours or 72) for e in inputs.expectations])
    session.add_all([Refund(refund_id=r.refund_id, advertiser_id=adv, transaction_id=r.transaction_id,
                            amount=r.amount, created_at=r.created_at,
                            items=jsonable([{"product_id": i.product_id, "quantity": i.quantity,
                                             "unit_price": i.unit_price} for i in r.items])) for r in inputs.refunds])
    session.add_all([EventAudit(
        audit_id=a.audit_id, advertiser_id=adv, event_name=a.event_name, transaction_id=a.transaction_id,
        session_id=a.session_id, attempted_at=a.attempted_at, attempt_number=a.attempt_number,
        delivery_status=a.delivery_status, validation_outcome=a.validation_outcome,
        validation_errors=list(a.validation_errors), data_source="fixture") for a in inputs.audit])
    session.commit()
    n_events = load_analytics(session, adv, inputs.analytics, batch_id="fixture")
    return {"orders": len(inputs.orders), "refunds": len(inputs.refunds), "audit": len(inputs.audit),
            "analytics_events": n_events}


def export_ledger_snapshot(session: Session, adv: str, out_path: Path) -> int:
    """Write app orders as newline-delimited JSON for a BigQuery batch load (no streaming)."""
    orders = session.scalars(select(Order).where(Order.advertiser_id == adv, Order.data_source == "app")
                             .options(selectinload(Order.items))).all()
    exps = {e.transaction_id: e for e in session.scalars(
        select(MeasurementExpectation).where(MeasurementExpectation.advertiser_id == adv))}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w") as fh:
        for o in orders:
            e = exps.get(o.transaction_id)
            fh.write(json.dumps(jsonable({
                "advertiser_id": adv, "transaction_id": o.transaction_id, "created_at": o.created_at,
                "subtotal": o.subtotal, "tax": o.tax, "shipping": o.shipping, "currency": o.currency,
                "status": o.status, "session_id": o.session_id, "utm_source": o.utm_source,
                "utm_medium": o.utm_medium, "utm_campaign": o.utm_campaign,
                "consent_eligible": e.consent_eligible if e else None,
                "window_hours": e.window_hours if e else None,
                "items": [{"product_id": i.product_id, "quantity": i.quantity, "unit_price": i.unit_price}
                          for i in o.items],
                "source": "ledger_snapshot",
            })) + "\n")
    return len(orders)


def money_or_none(v: Decimal | None) -> str | None:
    return None if v is None else format(v, "f")


def parse_as_of(v: str | None) -> datetime:
    from .db import utcnow

    return parse_ts(v) if v else utcnow()
