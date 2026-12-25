"""AdSignal HTTP API (FastAPI)."""

from __future__ import annotations

import os
import secrets
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .. import __version__
from ..auth import Principal, require_role
from ..config import AdvertiserConfig, advertisers
from ..db import (
    AnalyticsEventRow,
    EventAudit,
    FindingRow,
    MeasurementExpectation,
    Order,
    OrderItem,
    ReconciliationResultRow,
    Refund,
    ValidationRun,
    get_session,
    init_engine,
    session_scope,
    sync_advertisers,
    utcnow,
)
from ..pricing import PricingError, expected_value, money, price_order
from ..reconciliation.rules import RULES
from ..repository import latest_run, run_validation
from .schemas import (
    CampaignIn,
    EventAuditIn,
    EventAuditOut,
    FindingPatch,
    LineOut,
    OrderIn,
    OrderOut,
    RefundIn,
    RefundOut,
    ValidationRunIn,
)

Source = Literal["ga4_export", "fixture"]
DB = Annotated[Session, Depends(get_session)]
Storefront = Annotated[Principal, Depends(require_role("storefront"))]
Agency = Annotated[Principal, Depends(require_role("agency"))]


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not os.environ.get("ADSIGNAL_SKIP_DB_INIT"):
        init_engine()
        with session_scope() as s:
            sync_advertisers(s, advertisers())
    yield


app = FastAPI(title="AdSignal API", version=__version__, lifespan=lifespan,
              description="Conversion measurement and troubleshooting. Portfolio project; synthetic data only.")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.environ.get(
        "ADSIGNAL_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,https://localhost:5173,https://127.0.0.1:5173").split(",") if o.strip()],
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["X-API-Key", "Content-Type"],
)


def _cfg(advertiser_id: str) -> AdvertiserConfig:
    cfg = advertisers().get(advertiser_id)
    if cfg is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "advertiser not found")
    return cfg


def _order_out(o: Order, cfg: AdvertiserConfig, exp: MeasurementExpectation | None,
               refunded: Counter | None = None) -> OrderOut:
    refunded = refunded or Counter()
    lines = []
    for i in o.items:
        p = cfg.product(i.product_id)
        lines.append(LineOut(product_id=i.product_id, name=p.name if p else i.product_id,
                             category=p.category if p else "", quantity=i.quantity, unit_price=i.unit_price,
                             refunded_quantity=refunded[i.product_id]))
    return OrderOut(
        transaction_id=o.transaction_id, order_number=o.transaction_id.split("-", 1)[1],
        advertiser_id=o.advertiser_id, created_at=o.created_at, status=o.status, currency=o.currency,
        subtotal=o.subtotal, tax=o.tax, shipping=o.shipping, total=money(o.subtotal + o.tax + o.shipping),
        analytics_value=expected_value(cfg, o.subtotal, o.tax, o.shipping),
        value_definition=cfg.measurement.value_definition, items=lines,
        analytics_consent="granted" if (exp is None or exp.consent_eligible) else "denied",
        campaign=CampaignIn(source=o.utm_source, medium=o.utm_medium, campaign=o.utm_campaign),
    )


def _refunded_quantities(db: Session, txn: str) -> Counter:
    c: Counter = Counter()
    for r in db.scalars(select(Refund).where(Refund.transaction_id == txn)):
        for line in r.items:
            c[line["product_id"]] += int(line["quantity"])
    return c


def _get_order(db: Session, advertiser_id: str, txn: str) -> Order:
    o = db.scalars(select(Order).where(Order.transaction_id == txn, Order.advertiser_id == advertiser_id)
                   .options(selectinload(Order.items))).first()
    if o is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "order not found")
    return o


# ---- public / storefront -------------------------------------------------------------

@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": __version__}


@app.get("/storefront/catalog")
def storefront_catalog(principal: Storefront) -> dict:
    cfg = _cfg(principal.sole_advertiser)
    return {
        "advertiser_id": cfg.advertiser_id, "name": cfg.name, "currency": cfg.currency,
        "brand": cfg.brand.model_dump(mode="json"),
        "value_definition": cfg.measurement.value_definition, "event_names": cfg.measurement.event_names,
        "pricing": cfg.pricing.model_dump(mode="json"),
        "catalog": [p.model_dump(mode="json") for p in cfg.catalog],
    }


@app.post("/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def create_order(body: OrderIn, principal: Storefront, db: DB) -> OrderOut:
    cfg = _cfg(principal.sole_advertiser)  # tenant comes from the key, never from the body
    try:
        priced = price_order(cfg, [(li.product_id, li.quantity) for li in body.items])
    except PricingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    txn = f"{cfg.transaction_prefix}-{secrets.token_hex(5).upper()}"
    order = Order(
        transaction_id=txn, advertiser_id=cfg.advertiser_id, created_at=utcnow(), subtotal=priced.subtotal,
        tax=priced.tax, shipping=priced.shipping, currency=cfg.currency, status="confirmed",
        session_id=body.session_id, utm_source=body.campaign.source, utm_medium=body.campaign.medium,
        utm_campaign=body.campaign.campaign, data_source="app",
        items=[OrderItem(product_id=li.product_id, quantity=li.quantity, unit_price=li.unit_price)
               for li in priced.lines],
    )
    exp = MeasurementExpectation(transaction_id=txn, advertiser_id=cfg.advertiser_id,
                                 consent_eligible=body.analytics_consent == "granted",
                                 expected_event="purchase", window_hours=cfg.measurement.delivery_window_hours)
    db.add(order)
    db.flush()
    db.add(exp)
    db.commit()
    return _order_out(order, cfg, exp)


@app.get("/orders/{transaction_id}", response_model=OrderOut)
def get_order(transaction_id: str, principal: Storefront, db: DB) -> OrderOut:
    cfg = _cfg(principal.sole_advertiser)
    o = _get_order(db, cfg.advertiser_id, transaction_id)
    return _order_out(o, cfg, db.get(MeasurementExpectation, transaction_id), _refunded_quantities(db, transaction_id))


@app.post("/refunds", response_model=RefundOut, status_code=status.HTTP_201_CREATED)
def create_refund(body: RefundIn, principal: Storefront, db: DB) -> RefundOut:
    cfg = _cfg(principal.sole_advertiser)
    o = _get_order(db, cfg.advertiser_id, body.transaction_id)
    purchased = {i.product_id: i for i in o.items}
    already = _refunded_quantities(db, o.transaction_id)
    lines, amount = [], Decimal("0")
    for li in body.items:
        item = purchased.get(li.product_id)
        if item is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{li.product_id} is not on this order")
        if already[li.product_id] + li.quantity > item.quantity:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                f"refund quantity for {li.product_id} exceeds purchased quantity")
        already[li.product_id] += li.quantity
        lines.append({"product_id": li.product_id, "quantity": li.quantity, "unit_price": format(item.unit_price, "f")})
        amount += item.unit_price * li.quantity
    # Product amount only; tax/shipping refunds are out of scope and kept separate by design.
    refund = Refund(refund_id=f"RF-{secrets.token_hex(6).upper()}", advertiser_id=cfg.advertiser_id,
                    transaction_id=o.transaction_id, items=lines, amount=money(amount), created_at=utcnow())
    fully = all(already[pid] >= it.quantity for pid, it in purchased.items())
    o.status = "refunded" if fully else "partially_refunded"
    db.add(refund)
    db.commit()
    return RefundOut(refund_id=refund.refund_id, transaction_id=o.transaction_id, amount=refund.amount,
                     currency=o.currency, items=lines, created_at=refund.created_at, order_status=o.status)


@app.post("/event-audit", response_model=EventAuditOut, status_code=status.HTTP_201_CREATED)
def record_event_audit(body: EventAuditIn, principal: Storefront, db: DB) -> EventAuditOut:
    """First-party record of an emission attempt. Contains no personal data."""
    row = EventAudit(
        audit_id=f"au-{uuid.uuid4().hex}", advertiser_id=principal.sole_advertiser, event_name=body.event_name,
        transaction_id=body.transaction_id, session_id=body.session_id, attempted_at=utcnow(),
        attempt_number=body.attempt_number, delivery_status=body.delivery_status,
        validation_outcome=body.validation_outcome, validation_errors=body.validation_errors, data_source="app")
    db.add(row)
    db.commit()
    return EventAuditOut(audit_id=row.audit_id, attempted_at=row.attempted_at)


# ---- agency ------------------------------------------------------------------------------

@app.get("/advertisers")
def list_advertisers(principal: Agency) -> list[dict]:
    return [{"advertiser_id": c.advertiser_id, "name": c.name, "currency": c.currency,
             "config_version": c.config_version, "value_definition": c.measurement.value_definition,
             "delivery_window_hours": c.measurement.delivery_window_hours,
             "reporting_timezone": c.reporting_timezone}
            for c in advertisers().values() if c.advertiser_id in principal.advertisers]


@app.get("/rules")
def list_rules(principal: Agency) -> list[dict]:
    return [{"rule_id": r.rule_id, "label": r.label, "severity": r.severity.value, "title": r.title,
             "default_fix": r.default_fix} for r in RULES.values()]


@app.post("/validation-runs", status_code=status.HTTP_201_CREATED)
def create_validation_run(body: ValidationRunIn, principal: Agency, db: DB) -> dict:
    cfg = _cfg(principal.require_advertiser(body.advertiser_id))
    as_of = body.as_of or utcnow()
    if as_of.tzinfo is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "as_of must include a UTC offset")
    run, out = run_validation(db, cfg, body.analytics_source, as_of)
    return {"run_id": run.run_id, "advertiser_id": run.advertiser_id, "analytics_source": run.analytics_source,
            "as_of": run.as_of, "summary": out.summary, "findings": len(out.findings)}


@app.get("/validation-runs")
def list_validation_runs(principal: Agency, db: DB, advertiser_id: str, limit: int = Query(20, le=100)) -> list[dict]:
    principal.require_advertiser(advertiser_id)
    runs = db.scalars(select(ValidationRun).where(ValidationRun.advertiser_id == advertiser_id)
                      .order_by(ValidationRun.run_id.desc()).limit(limit)).all()
    return [{"run_id": r.run_id, "analytics_source": r.analytics_source, "as_of": r.as_of,
             "created_at": r.created_at, "config_version": r.config_version, "summary": r.summary} for r in runs]


def _run_or_latest(db: Session, advertiser_id: str, run_id: int | None, source: Source | None) -> ValidationRun | None:
    if run_id is not None:
        run = db.get(ValidationRun, run_id)
        if run is None or run.advertiser_id != advertiser_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "validation run not found")
        return run
    return latest_run(db, advertiser_id, source)


def _finding_dict(f: FindingRow) -> dict:
    return {c: getattr(f, c) for c in ("id", "run_id", "advertiser_id", "rule_id", "label", "severity",
                                       "transaction_id", "title", "evidence", "expected", "observed",
                                       "root_cause_hypothesis", "suggested_fix", "record_refs",
                                       "resolution_status", "resolution_note")}


@app.get("/findings")
def list_findings(principal: Agency, db: DB, advertiser_id: str, run_id: int | None = None,
                  analytics_source: Source | None = None, severity: str | None = None, label: str | None = None,
                  resolution_status: str | None = None, transaction_id: str | None = None) -> dict:
    principal.require_advertiser(advertiser_id)
    run = _run_or_latest(db, advertiser_id, run_id, analytics_source)
    if run is None:
        return {"run": None, "findings": []}
    q = select(FindingRow).where(FindingRow.run_id == run.run_id, FindingRow.advertiser_id == advertiser_id)
    if severity:
        q = q.where(FindingRow.severity == severity)
    if label:
        q = q.where(FindingRow.label == label)
    if resolution_status:
        q = q.where(FindingRow.resolution_status == resolution_status)
    if transaction_id:
        q = q.where(FindingRow.transaction_id == transaction_id)
    rows = db.scalars(q.order_by(FindingRow.id)).all()
    return {"run": {"run_id": run.run_id, "as_of": run.as_of, "analytics_source": run.analytics_source},
            "findings": [_finding_dict(f) for f in rows]}


@app.patch("/findings/{finding_id}")
def update_finding(finding_id: int, body: FindingPatch, principal: Agency, db: DB) -> dict:
    f = db.get(FindingRow, finding_id)
    if f is None or f.advertiser_id not in principal.advertisers:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "finding not found")
    f.resolution_status = body.resolution_status
    f.resolution_note = body.resolution_note
    db.commit()
    return _finding_dict(f)


@app.get("/reports/funnel")
def funnel_report(principal: Agency, db: DB, advertiser_id: str, analytics_source: Source = "fixture") -> dict:
    principal.require_advertiser(advertiser_id)
    rows = db.execute(
        select(AnalyticsEventRow.event_name, func.count(), func.count(func.distinct(AnalyticsEventRow.session_id)))
        .where(AnalyticsEventRow.advertiser_id == advertiser_id, AnalyticsEventRow.source == analytics_source)
        .group_by(AnalyticsEventRow.event_name)).all()
    counts = {name: {"events": n, "sessions": s} for name, n, s in rows}
    ledger_src = "fixture" if analytics_source == "fixture" else "app"
    orders = db.scalar(select(func.count()).select_from(Order).where(
        Order.advertiser_id == advertiser_id, Order.data_source == ledger_src)) or 0
    eligible = db.scalar(select(func.count()).select_from(MeasurementExpectation).join(
        Order, Order.transaction_id == MeasurementExpectation.transaction_id).where(
        Order.advertiser_id == advertiser_id, Order.data_source == ledger_src,
        MeasurementExpectation.consent_eligible.is_(True))) or 0
    steps = ["view_item", "add_to_cart", "begin_checkout", "purchase", "refund"]
    return {"advertiser_id": advertiser_id, "analytics_source": analytics_source,
            "is_synthetic": analytics_source == "fixture",
            "steps": [{"event_name": s, **counts.get(s, {"events": 0, "sessions": 0})} for s in steps],
            "ledger_orders": orders, "ledger_consent_eligible_orders": eligible}


@app.get("/reports/reconciliation")
def reconciliation_report(principal: Agency, db: DB, advertiser_id: str, run_id: int | None = None,
                          analytics_source: Source | None = None, state: str | None = None,
                          limit: int = Query(200, le=2000), offset: int = 0) -> dict:
    principal.require_advertiser(advertiser_id)
    run = _run_or_latest(db, advertiser_id, run_id, analytics_source)
    if run is None:
        return {"run": None, "summary": None, "results": [], "total": 0}
    q = select(ReconciliationResultRow).where(ReconciliationResultRow.run_id == run.run_id)
    if state:
        q = q.where(ReconciliationResultRow.state == state)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(ReconciliationResultRow.id).limit(limit).offset(offset)).all()
    return {"run": {"run_id": run.run_id, "as_of": run.as_of, "analytics_source": run.analytics_source,
                    "config_version": run.config_version},
            "summary": run.summary, "total": total, "results": [r.detail for r in rows]}


@app.get("/reports/daily")
def daily_report(principal: Agency, db: DB, advertiser_id: str, run_id: int | None = None,
                 analytics_source: Source | None = None) -> dict:
    """Per-day reconciliation for one run, bucketed by the advertiser's reporting timezone."""
    principal.require_advertiser(advertiser_id)
    cfg = _cfg(advertiser_id)
    run = _run_or_latest(db, advertiser_id, run_id, analytics_source)
    if run is None:
        return {"run": None, "reporting_timezone": cfg.reporting_timezone, "days": []}
    tz = ZoneInfo(cfg.reporting_timezone)
    days: dict[str, dict] = {}
    rows = db.scalars(select(ReconciliationResultRow).where(
        ReconciliationResultRow.run_id == run.run_id, ReconciliationResultRow.event_id.is_(None)))
    for r in rows:
        d = r.detail
        day = datetime.fromisoformat(d["created_at"]).astimezone(tz).date().isoformat()
        b = days.setdefault(day, {"date": day, "orders": 0, "eligible": 0, "observed": 0, "closed": 0,
                                  "expected_value": Decimal(0), "observed_value": Decimal(0), "states": Counter()})
        b["orders"] += 1
        b["states"][d["state"]] += 1
        if d["consent_eligible"]:
            b["eligible"] += 1
            if d["analytics_event_ids"]:
                b["observed"] += 1
            if d["state"] != "PENDING_EXPORT":
                b["closed"] += 1
                b["expected_value"] += Decimal(d["expected_value"])
                b["observed_value"] += Decimal(d["observed_value"] or 0)
    out = []
    for day in sorted(days):
        b = days[day]
        out.append({**b, "expected_value": format(money(b["expected_value"]), "f"),
                    "observed_value": format(money(b["observed_value"]), "f"), "states": dict(b["states"])})
    return {"run": {"run_id": run.run_id, "as_of": run.as_of, "analytics_source": run.analytics_source},
            "reporting_timezone": cfg.reporting_timezone, "currency": cfg.currency, "days": out}


@app.get("/transactions/{transaction_id}")
def transaction_detail(transaction_id: str, principal: Agency, db: DB, advertiser_id: str) -> dict:
    """Underlying test records for one transaction, linked from findings."""
    principal.require_advertiser(advertiser_id)
    cfg = _cfg(advertiser_id)
    o = _get_order(db, advertiser_id, transaction_id)
    exp = db.get(MeasurementExpectation, transaction_id)
    audit = db.scalars(select(EventAudit).where(EventAudit.advertiser_id == advertiser_id,
                                                EventAudit.transaction_id == transaction_id)
                       .order_by(EventAudit.attempted_at)).all()
    analytics = db.scalars(select(AnalyticsEventRow).where(
        AnalyticsEventRow.advertiser_id == advertiser_id,
        (AnalyticsEventRow.transaction_id == transaction_id)
        | ((AnalyticsEventRow.session_id == o.session_id) & (AnalyticsEventRow.session_id.is_not(None))))
        .order_by(AnalyticsEventRow.event_time)).all()
    refunds = db.scalars(select(Refund).where(Refund.transaction_id == transaction_id)).all()
    run = latest_run(db, advertiser_id, "fixture" if o.data_source == "fixture" else "ga4_export")
    result = findings = None
    if run:
        r = db.scalars(select(ReconciliationResultRow).where(
            ReconciliationResultRow.run_id == run.run_id,
            ReconciliationResultRow.transaction_id == transaction_id,
            ReconciliationResultRow.event_id.is_(None))).first()
        result = r.detail if r else None
        findings = [_finding_dict(f) for f in db.scalars(select(FindingRow).where(
            FindingRow.run_id == run.run_id, FindingRow.transaction_id == transaction_id))]
    return {
        "order": _order_out(o, cfg, exp, _refunded_quantities(db, transaction_id)).model_dump(mode="json"),
        "data_source": o.data_source,
        "session_id": o.session_id,
        "expectation": None if exp is None else {"consent_eligible": exp.consent_eligible,
                                                 "expected_event": exp.expected_event,
                                                 "window_hours": exp.window_hours},
        "event_audit": [{c: getattr(a, c) for c in ("audit_id", "event_name", "transaction_id", "attempted_at",
                                                     "attempt_number", "delivery_status", "validation_outcome",
                                                     "validation_errors")} for a in audit],
        "analytics_events": [{c: getattr(a, c) for c in ("event_id", "source", "event_name", "event_time",
                                                         "transaction_id", "value", "tax", "shipping", "currency",
                                                         "items", "campaign", "batch_id")} for a in analytics],
        "refunds": [{"refund_id": r.refund_id, "amount": r.amount, "items": r.items, "created_at": r.created_at}
                    for r in refunds],
        "latest_result": result,
        "findings": findings or [],
    }
