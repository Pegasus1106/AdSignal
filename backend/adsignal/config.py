"""Advertiser configuration: loading and validation.

Each advertiser is described by a versioned YAML file in ``config/advertisers``.
New advertisers are onboarded by adding a file, not by forking code.
"""

from __future__ import annotations

import os
import re
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_DIR = REPO_ROOT / "config" / "advertisers"

CANONICAL_EVENTS = ("view_item", "add_to_cart", "begin_checkout", "purchase", "refund")
REQUIRED_FIELD_MAPPINGS = ("transaction_id", "value", "currency", "items")
ISO_4217 = re.compile(r"^[A-Z]{3}$")


class Product(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    product_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=100)
    price: Decimal = Field(gt=0, decimal_places=2)
    description: str | None = Field(default=None, max_length=500)


class Brand(BaseModel):
    """Storefront presentation only; has no effect on measurement."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tagline: str | None = Field(default=None, max_length=120)
    accent_color: str = Field(default="#1a5fb4", pattern=r"^#[0-9a-fA-F]{6}$")


class Pricing(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tax_rate: Decimal = Field(ge=0, lt=1)
    shipping_flat: Decimal = Field(ge=0, decimal_places=2)
    free_shipping_over: Decimal | None = Field(default=None, ge=0)


class Measurement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    value_definition: Literal["items_subtotal", "order_total"]
    delivery_window_hours: int = Field(ge=1, le=24 * 14)
    amount_tolerance: Decimal = Field(default=Decimal("0.01"), ge=0)
    compare_fields: tuple[Literal["value", "tax", "shipping", "items"], ...] = ("value", "items")
    event_names: dict[str, str]
    field_mappings: dict[str, str]

    @field_validator("event_names")
    @classmethod
    def _all_events_named(cls, v: dict[str, str]) -> dict[str, str]:
        missing = [e for e in CANONICAL_EVENTS if e not in v]
        if missing:
            raise ValueError(f"event_names missing canonical events: {missing}")
        unknown = [e for e in v if e not in CANONICAL_EVENTS]
        if unknown:
            raise ValueError(f"event_names has unknown canonical events: {unknown}")
        names = list(v.values())
        if len(set(names)) != len(names):
            raise ValueError("event_names must map each canonical event to a distinct name")
        for name in names:
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,39}", name):
                raise ValueError(f"invalid GA4 event name: {name!r}")
        return v

    @field_validator("field_mappings")
    @classmethod
    def _required_mappings(cls, v: dict[str, str]) -> dict[str, str]:
        missing = [f for f in REQUIRED_FIELD_MAPPINGS if f not in v]
        if missing:
            raise ValueError(f"field_mappings missing required fields: {missing}")
        return v

    def canonical_event(self, ga4_name: str) -> str | None:
        """Map an advertiser-specific GA4 event name back to the canonical name."""
        for canonical, name in self.event_names.items():
            if name == ga4_name:
                return canonical
        return None


class AdvertiserConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    config_version: int = Field(ge=1)
    advertiser_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    name: str = Field(min_length=1, max_length=200)
    currency: str
    transaction_prefix: str = Field(pattern=r"^[A-Z]{2,5}$")
    reporting_timezone: str
    brand: Brand = Field(default_factory=Brand)
    pricing: Pricing
    measurement: Measurement
    catalog: tuple[Product, ...] = Field(min_length=1)

    @field_validator("currency")
    @classmethod
    def _currency(cls, v: str) -> str:
        if not ISO_4217.match(v):
            raise ValueError("currency must be an ISO 4217 code such as USD")
        return v

    @field_validator("reporting_timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"unknown IANA timezone: {v}") from exc
        return v

    @model_validator(mode="after")
    def _catalog_consistent(self) -> "AdvertiserConfig":
        ids = [p.product_id for p in self.catalog]
        if len(set(ids)) != len(ids):
            raise ValueError("catalog product_id values must be unique")
        bad = [i for i in ids if not i.startswith(self.transaction_prefix + "-")]
        if bad:
            raise ValueError(f"catalog product_ids must start with '{self.transaction_prefix}-': {bad}")
        return self

    def product(self, product_id: str) -> Product | None:
        return next((p for p in self.catalog if p.product_id == product_id), None)


class ConfigError(ValueError):
    pass


def load_advertiser_file(path: Path) -> AdvertiserConfig:
    with path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    if not isinstance(raw, dict):
        raise ConfigError(f"{path.name}: expected a YAML mapping")
    try:
        cfg = AdvertiserConfig.model_validate(raw)
    except ValueError as exc:
        raise ConfigError(f"{path.name}: {exc}") from exc
    if path.stem != cfg.advertiser_id:
        raise ConfigError(f"{path.name}: file name must match advertiser_id '{cfg.advertiser_id}'")
    return cfg


def load_all_advertisers(config_dir: Path | None = None) -> dict[str, AdvertiserConfig]:
    config_dir = config_dir or Path(os.environ.get("ADSIGNAL_CONFIG_DIR", DEFAULT_CONFIG_DIR))
    configs: dict[str, AdvertiserConfig] = {}
    prefixes: dict[str, str] = {}
    for path in sorted(config_dir.glob("*.yaml")):
        cfg = load_advertiser_file(path)
        if cfg.transaction_prefix in prefixes:
            raise ConfigError(
                f"{path.name}: transaction_prefix '{cfg.transaction_prefix}' already used by "
                f"{prefixes[cfg.transaction_prefix]}; prefixes must be globally unique"
            )
        prefixes[cfg.transaction_prefix] = cfg.advertiser_id
        configs[cfg.advertiser_id] = cfg
    if not configs:
        raise ConfigError(f"no advertiser configs found in {config_dir}")
    return configs


@lru_cache(maxsize=1)
def advertisers() -> dict[str, AdvertiserConfig]:
    return load_all_advertisers()
