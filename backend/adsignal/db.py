"""Database engine and ORM models for the local PostgreSQL ledger.

Tables follow the plan's internal data model. This is not a list of fields
sent to GA4; only mapped, non-personal parameters leave the browser.
SQLite is supported for tests and quick local runs (DATABASE_URL=sqlite:///...).
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Iterator

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    create_engine,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from sqlalchemy.types import TypeDecorator

DEFAULT_DATABASE_URL = "postgresql+psycopg://adsignal:adsignal_local_dev@127.0.0.1:5432/adsignal"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Store timezone-aware UTC; return aware datetimes even on SQLite."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime passed to a UTC column")
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


Money = Numeric(12, 2, asdecimal=True)


class Base(DeclarativeBase):
    pass


class Advertiser(Base):
    __tablename__ = "advertisers"
    advertiser_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(3))
    config_version: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Order(Base):
    __tablename__ = "orders"
    transaction_id: Mapped[str] = mapped_column(String(64), primary_key=True)  # globally unique, prefixed
    advertiser_id: Mapped[str] = mapped_column(ForeignKey("advertisers.advertiser_id"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    subtotal: Mapped[Decimal] = mapped_column(Money)
    tax: Mapped[Decimal] = mapped_column(Money)
    shipping: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(32))
    session_id: Mapped[str | None] = mapped_column(String(64), index=True)
    utm_source: Mapped[str | None] = mapped_column(String(100))
    utm_medium: Mapped[str | None] = mapped_column(String(100))
    utm_campaign: Mapped[str | None] = mapped_column(String(200))
    data_source: Mapped[str] = mapped_column(String(16), default="app")  # app | fixture
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan")


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(ForeignKey("orders.transaction_id"), index=True)
    product_id: Mapped[str] = mapped_column(String(64))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(Money)
    order: Mapped[Order] = relationship(back_populates="items")


class Refund(Base):
    __tablename__ = "refunds"
    refund_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    advertiser_id: Mapped[str] = mapped_column(ForeignKey("advertisers.advertiser_id"), index=True)
    transaction_id: Mapped[str] = mapped_column(ForeignKey("orders.transaction_id"), index=True)
    items: Mapped[list[dict]] = mapped_column(JSON)  # [{product_id, quantity, unit_price}]
    amount: Mapped[Decimal] = mapped_column(Money)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class MeasurementExpectation(Base):
    __tablename__ = "measurement_expectations"
    transaction_id: Mapped[str] = mapped_column(ForeignKey("orders.transaction_id"), primary_key=True)
    advertiser_id: Mapped[str] = mapped_column(ForeignKey("advertisers.advertiser_id"), index=True)
    consent_eligible: Mapped[bool] = mapped_column(Boolean)
    expected_event: Mapped[str] = mapped_column(String(32), default="purchase")
    window_hours: Mapped[int] = mapped_column(Integer)


class EventAudit(Base):
    __tablename__ = "event_audit"
    audit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    advertiser_id: Mapped[str] = mapped_column(ForeignKey("advertisers.advertiser_id"), index=True)
    event_name: Mapped[str] = mapped_column(String(40))
    transaction_id: Mapped[str | None] = mapped_column(String(64), index=True)  # as sent in payload
    session_id: Mapped[str | None] = mapped_column(String(64))
    attempted_at: Mapped[datetime] = mapped_column(UTCDateTime)
    attempt_number: Mapped[int] = mapped_column(Integer)
    delivery_status: Mapped[str] = mapped_column(String(32))
    validation_outcome: Mapped[str] = mapped_column(String(16))
    validation_errors: Mapped[list[str]] = mapped_column(JSON, default=list)
    data_source: Mapped[str] = mapped_column(String(16), default="app")


class AnalyticsEventRow(Base):
    """Normalized analytics observations. `source` separates real GA4 export rows from fixtures."""

    __tablename__ = "analytics_events"
    event_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    advertiser_id: Mapped[str] = mapped_column(ForeignKey("advertisers.advertiser_id"), index=True)
    source: Mapped[str] = mapped_column(String(16), index=True)  # ga4_export | fixture
    event_name: Mapped[str] = mapped_column(String(40), index=True)
    event_time: Mapped[datetime] = mapped_column(UTCDateTime)
    transaction_id: Mapped[str | None] = mapped_column(String(64), index=True)
    value: Mapped[Decimal | None] = mapped_column(Money)
    tax: Mapped[Decimal | None] = mapped_column(Money)
    shipping: Mapped[Decimal | None] = mapped_column(Money)
    currency: Mapped[str | None] = mapped_column(String(3))
    items: Mapped[list[dict]] = mapped_column(JSON, default=list)
    session_id: Mapped[str | None] = mapped_column(String(64))
    campaign: Mapped[dict] = mapped_column(JSON, default=dict)
    batch_id: Mapped[str] = mapped_column(String(64))
    loaded_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ValidationRun(Base):
    __tablename__ = "validation_runs"
    run_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    advertiser_id: Mapped[str] = mapped_column(ForeignKey("advertisers.advertiser_id"), index=True)
    analytics_source: Mapped[str] = mapped_column(String(16))
    as_of: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    config_version: Mapped[int] = mapped_column(Integer)
    summary: Mapped[dict] = mapped_column(JSON)


class ReconciliationResultRow(Base):
    __tablename__ = "reconciliation_results"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("validation_runs.run_id"), index=True)
    advertiser_id: Mapped[str] = mapped_column(String(64), index=True)
    transaction_id: Mapped[str | None] = mapped_column(String(64), index=True)
    event_id: Mapped[str | None] = mapped_column(String(160))  # for orphan rows
    state: Mapped[str] = mapped_column(String(32), index=True)
    detail: Mapped[dict] = mapped_column(JSON)


class FindingRow(Base):
    __tablename__ = "findings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("validation_runs.run_id"), index=True)
    advertiser_id: Mapped[str] = mapped_column(String(64), index=True)
    rule_id: Mapped[str] = mapped_column(String(16))
    label: Mapped[str] = mapped_column(String(40), index=True)
    severity: Mapped[str] = mapped_column(String(16), index=True)
    transaction_id: Mapped[str | None] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(200))
    evidence: Mapped[dict] = mapped_column(JSON)
    expected: Mapped[dict] = mapped_column(JSON)
    observed: Mapped[dict] = mapped_column(JSON)
    root_cause_hypothesis: Mapped[str] = mapped_column(Text)
    suggested_fix: Mapped[str] = mapped_column(Text)
    record_refs: Mapped[list[dict]] = mapped_column(JSON)
    resolution_status: Mapped[str] = mapped_column(String(16), default="open")  # open|acknowledged|resolved|wont_fix
    resolution_note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_findings_adv_status", "advertiser_id", "resolution_status"),)


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def init_engine(url: str | None = None) -> Engine:
    global _engine, _SessionLocal
    url = url or database_url()
    kwargs: dict[str, Any] = {"future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            from sqlalchemy.pool import StaticPool

            kwargs["poolclass"] = StaticPool
    _engine = create_engine(url, **kwargs)
    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    Base.metadata.create_all(_engine)
    return _engine


def get_session() -> Iterator[Session]:
    if _SessionLocal is None:
        init_engine()
    assert _SessionLocal is not None
    with _SessionLocal() as session:
        yield session


def session_scope() -> Session:
    if _SessionLocal is None:
        init_engine()
    assert _SessionLocal is not None
    return _SessionLocal()


def sync_advertisers(session: Session, configs: dict) -> None:
    for cfg in configs.values():
        row = session.get(Advertiser, cfg.advertiser_id)
        if row is None:
            session.add(Advertiser(advertiser_id=cfg.advertiser_id, name=cfg.name, currency=cfg.currency,
                                   config_version=cfg.config_version))
        else:
            row.name, row.currency, row.config_version = cfg.name, cfg.currency, cfg.config_version
    session.commit()

