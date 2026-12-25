import shutil
from pathlib import Path

import pytest
import yaml

from adsignal.config import DEFAULT_CONFIG_DIR, ConfigError, load_all_advertisers, load_advertiser_file


def test_shipped_configs_are_valid():
    configs = load_all_advertisers()
    assert set(configs) == {"northwind_outdoor", "lumen_beauty", "kestrel_books"}
    assert {c.currency for c in configs.values()} == {"USD", "EUR", "GBP"}


def _write(tmp: Path, name: str, data: dict) -> Path:
    p = tmp / f"{name}.yaml"
    p.write_text(yaml.safe_dump(data))
    return p


def _base() -> dict:
    return yaml.safe_load((DEFAULT_CONFIG_DIR / "northwind_outdoor.yaml").read_text())


@pytest.mark.parametrize("mutate,msg", [
    (lambda d: d.update(currency="usd"), "ISO 4217"),
    (lambda d: d.update(reporting_timezone="Mars/Base"), "timezone"),
    (lambda d: d["measurement"]["event_names"].pop("refund"), "missing canonical"),
    (lambda d: d["measurement"]["event_names"].update(refund="purchase"), "distinct"),
    (lambda d: d["measurement"]["field_mappings"].pop("currency"), "currency"),
    (lambda d: d["measurement"].update(value_definition="gross"), "value_definition"),
    (lambda d: d["catalog"][0].update(product_id="XYZ-1"), "must start with"),
    (lambda d: d.update(unexpected_key=1), "Extra inputs"),
])
def test_invalid_configs_rejected(tmp_path, mutate, msg):
    d = _base()
    mutate(d)
    with pytest.raises(ConfigError, match=msg):
        load_advertiser_file(_write(tmp_path, "northwind_outdoor", d))


def test_filename_must_match_id(tmp_path):
    with pytest.raises(ConfigError, match="file name"):
        load_advertiser_file(_write(tmp_path, "other_name", _base()))


def test_duplicate_prefix_rejected(tmp_path):
    shutil.copy(DEFAULT_CONFIG_DIR / "northwind_outdoor.yaml", tmp_path)
    d = _base()
    d["advertiser_id"] = "northwind_clone"
    _write(tmp_path, "northwind_clone", d)
    with pytest.raises(ConfigError, match="globally unique"):
        load_all_advertisers(tmp_path)


def test_onboarding_from_fresh_config(tmp_path):
    """A new advertiser is added with only a YAML file and reconciles without code changes."""
    for f in DEFAULT_CONFIG_DIR.glob("*.yaml"):
        shutil.copy(f, tmp_path)
    d = _base()
    d.update(advertiser_id="harbor_coffee", name="Harbor Coffee (fictional)", currency="CAD",
             transaction_prefix="HBC", reporting_timezone="America/Toronto")
    d["catalog"] = [{"product_id": "HBC-BEANS-1KG", "name": "House Blend 1kg", "category": "Coffee", "price": "32.00"}]
    _write(tmp_path, "harbor_coffee", d)
    configs = load_all_advertisers(tmp_path)
    assert configs["harbor_coffee"].currency == "CAD"

    from datetime import datetime, timezone
    from decimal import Decimal as D

    from adsignal.reconciliation import State, reconcile
    from adsignal.reconciliation.types import AnalyticsEvent, Expectation, Item, LedgerOrder

    now = datetime(2026, 12, 20, tzinfo=timezone.utc)
    items = (Item("HBC-BEANS-1KG", 1, D("32.00")),)
    o = LedgerOrder("harbor_coffee", "HBC-1", now.replace(day=10), D("32.00"), D("2.56"), D("6.95"), "CAD",
                    "confirmed", items, "s-x")
    e = AnalyticsEvent("e", "harbor_coffee", "purchase", now.replace(day=10), "fixture", "HBC-1", D("32.00"),
                       D("2.56"), D("6.95"), "CAD", items, "s-x")
    out = reconcile(configs["harbor_coffee"], orders=[o], expectations=[Expectation("harbor_coffee", "HBC-1", True)],
                    analytics=[e], audit=[], as_of=now)
    assert out.transactions[0].state == State.MATCHED
