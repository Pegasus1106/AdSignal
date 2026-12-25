from decimal import Decimal as D

from adsignal.config import advertisers
from adsignal.normalize import normalize_ga4_row

CFG = advertisers()["northwind_outdoor"]


def _param(key, **value):
    return {"key": key, "value": value}


def ga4_purchase(**over):
    row = {
        "event_date": "20261210",
        "event_timestamp": 1765360800000000,  # microseconds, UTC
        "event_name": "purchase",
        "user_pseudo_id": "123.456",
        "event_bundle_sequence_id": 7,
        "event_params": [
            _param("transaction_id", string_value="NWO-0000ABCDEF"),
            _param("value", double_value=223.0),
            _param("tax", double_value=17.84),
            _param("shipping", int_value=0),
            _param("currency", string_value="USD"),
            _param("demo_session_id", string_value="s-abc123"),
            _param("adsignal_campaign_source", string_value="google"),
            _param("adsignal_campaign_medium", string_value="cpc"),
            _param("adsignal_campaign_name", string_value="brand"),
        ],
        "ecommerce": {"transaction_id": "NWO-0000ABCDEF", "purchase_revenue": 223.0, "tax_value": 17.84},
        "items": [{"item_id": "NWO-TENT-2P", "quantity": 1, "price": 189.0},
                  {"item_id": "NWO-LAMP-HD", "quantity": 1, "price": 34.0}],
    }
    row.update(over)
    return row


def test_purchase_row():
    ev = normalize_ga4_row(ga4_purchase(), CFG)
    assert ev is not None
    assert ev.source == "ga4_export"
    assert ev.transaction_id == "NWO-0000ABCDEF"
    assert ev.value == D("223.0") and ev.tax == D("17.84") and ev.shipping == D("0")
    assert ev.currency == "USD"
    assert ev.event_time.isoformat() == "2025-12-10T10:00:00+00:00"
    assert [i.product_id for i in ev.items] == ["NWO-TENT-2P", "NWO-LAMP-HD"]
    assert ev.session_id == "s-abc123"
    assert ev.campaign.source == "google"


def test_session_campaign_fallback_and_missing_currency():
    row = ga4_purchase()
    row["event_params"] = [p for p in row["event_params"]
                           if p["key"] not in ("currency", "adsignal_campaign_source", "adsignal_campaign_medium",
                                               "adsignal_campaign_name")]
    row["session_traffic_source_last_click"] = {"manual_campaign": {"source": "newsletter", "medium": "email",
                                                                    "campaign_name": "dec"}}
    ev = normalize_ga4_row(row, CFG)
    assert ev.currency is None
    assert (ev.campaign.source, ev.campaign.medium, ev.campaign.campaign) == ("newsletter", "email", "dec")


def test_non_ecommerce_event_ignored():
    assert normalize_ga4_row(ga4_purchase(event_name="page_view"), CFG) is None


def test_not_set_transaction_id_is_none():
    row = ga4_purchase()
    row["event_params"] = [p for p in row["event_params"] if p["key"] != "transaction_id"]
    row["ecommerce"]["transaction_id"] = "(not set)"
    assert normalize_ga4_row(row, CFG).transaction_id is None


def test_bq_cli_json_rows_with_string_values():
    """`bq query --format=json` returns numbers as strings; normalization must handle that."""
    row = ga4_purchase(event_timestamp="1765360800000000")
    for p in row["event_params"]:
        p["value"] = {k: str(v) for k, v in p["value"].items()}
    row["items"] = [{"item_id": "NWO-TENT-2P", "quantity": "1", "price": "189.0"}]
    ev = normalize_ga4_row(row, CFG)
    assert ev.value == D("223.0") and ev.items[0].quantity == 1 and ev.items[0].unit_price == D("189.0")
    assert ev.event_time.year == 2025


def test_collected_traffic_source_fallback():
    row = ga4_purchase(collected_traffic_source={"manual_source": "newsletter", "manual_medium": "email",
                                                 "manual_campaign_name": "dec"})
    row["event_params"] = [p for p in row["event_params"] if not p["key"].startswith("adsignal_campaign_")]
    ev = normalize_ga4_row(row, CFG)
    assert (ev.campaign.source, ev.campaign.medium, ev.campaign.campaign) == ("newsletter", "email", "dec")


def test_custom_campaign_params_take_precedence():
    row = ga4_purchase(collected_traffic_source={"manual_source": "other"})
    assert normalize_ga4_row(row, CFG).campaign.source == "google"
