"""API behavior, server-side pricing, and tenant isolation (SQLite in-memory)."""

import os

os.environ["ADSIGNAL_SKIP_DB_INIT"] = "1"

import pytest
from fastapi.testclient import TestClient

from adsignal.api.main import app
from adsignal.auth import KeyStore, hash_secret, parse_keys, set_key_store
from adsignal.config import advertisers
from adsignal.db import init_engine, session_scope, sync_advertisers
from adsignal.fixtures.generator import generate, write
from adsignal.repository import import_fixtures

KEYS = {"nwo": "sf-nwo-secret", "lmb": "sf-lmb-secret", "agency": "ag-all", "agency_nwo": "ag-nwo-only"}


@pytest.fixture()
def client():
    init_engine("sqlite://")
    with session_scope() as s:
        sync_advertisers(s, advertisers())
    set_key_store(KeyStore(parse_keys({"keys": [
        {"key_id": "sf-nwo", "role": "storefront", "advertisers": ["northwind_outdoor"],
         "secret_sha256": hash_secret(KEYS["nwo"])},
        {"key_id": "sf-lmb", "role": "storefront", "advertisers": ["lumen_beauty"],
         "secret_sha256": hash_secret(KEYS["lmb"])},
        {"key_id": "ag", "role": "agency", "advertisers": ["northwind_outdoor", "lumen_beauty", "kestrel_books"],
         "secret_sha256": hash_secret(KEYS["agency"])},
        {"key_id": "ag-nwo", "role": "agency", "advertisers": ["northwind_outdoor"],
         "secret_sha256": hash_secret(KEYS["agency_nwo"])},
    ]})))
    yield TestClient(app)
    set_key_store(None)


def h(name):
    return {"X-API-Key": KEYS[name]}


ORDER = {"items": [{"product_id": "NWO-TENT-2P", "quantity": 1}, {"product_id": "NWO-LAMP-HD", "quantity": 2}],
         "session_id": "s-test-001", "analytics_consent": "granted",
         "campaign": {"source": "google", "medium": "cpc", "campaign": "brand"}}


def test_auth_required(client):
    assert client.post("/orders", json=ORDER).status_code == 401
    assert client.post("/orders", json=ORDER, headers={"X-API-Key": "nope"}).status_code == 401
    assert client.get("/advertisers", headers=h("nwo")).status_code == 403  # storefront cannot read reports
    assert client.post("/orders", json=ORDER, headers=h("agency")).status_code == 403


def test_create_order_server_pricing(client):
    r = client.post("/orders", json=ORDER, headers=h("nwo"))
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["transaction_id"].startswith("NWO-")
    assert o["subtotal"] == "257.00" and o["tax"] == "20.56" and o["shipping"] == "0.00"
    assert o["analytics_value"] == "257.00" and o["currency"] == "USD"
    assert o["campaign"]["source"] == "google"


def test_browser_cannot_choose_tenant_or_send_pii(client):
    body = dict(ORDER, advertiser_id="lumen_beauty")
    assert client.post("/orders", json=body, headers=h("nwo")).status_code == 422
    body = dict(ORDER, email="someone@example.com")
    assert client.post("/orders", json=body, headers=h("nwo")).status_code == 422
    body = dict(ORDER, items=[{"product_id": "NWO-TENT-2P", "quantity": 1, "unit_price": "0.01"}])
    assert client.post("/orders", json=body, headers=h("nwo")).status_code == 422
    # Another advertiser's product is unknown to this storefront.
    body = dict(ORDER, items=[{"product_id": "LMB-SER-VC", "quantity": 1}])
    assert client.post("/orders", json=body, headers=h("nwo")).status_code == 422


def test_campaign_values_sanitized(client):
    body = dict(ORDER, campaign={"source": "<script>", "medium": "cpc"})
    assert client.post("/orders", json=body, headers=h("nwo")).status_code == 422


def test_storefront_tenant_isolation(client):
    txn = client.post("/orders", json=ORDER, headers=h("nwo")).json()["transaction_id"]
    assert client.get(f"/orders/{txn}", headers=h("nwo")).status_code == 200
    assert client.get(f"/orders/{txn}", headers=h("lmb")).status_code == 404
    refund = {"transaction_id": txn, "items": [{"product_id": "NWO-LAMP-HD", "quantity": 1}]}
    assert client.post("/refunds", json=refund, headers=h("lmb")).status_code == 404


def test_agency_tenant_isolation(client):
    assert client.get("/findings", params={"advertiser_id": "lumen_beauty"}, headers=h("agency_nwo")).status_code == 404
    assert client.post("/validation-runs", json={"advertiser_id": "lumen_beauty"},
                       headers=h("agency_nwo")).status_code == 404
    advs = client.get("/advertisers", headers=h("agency_nwo")).json()
    assert [a["advertiser_id"] for a in advs] == ["northwind_outdoor"]


def test_refund_flow_and_limits(client):
    txn = client.post("/orders", json=ORDER, headers=h("nwo")).json()["transaction_id"]
    r = client.post("/refunds", json={"transaction_id": txn, "items": [{"product_id": "NWO-LAMP-HD", "quantity": 2}]},
                    headers=h("nwo"))
    assert r.status_code == 201 and r.json()["amount"] == "68.00"
    assert r.json()["order_status"] == "partially_refunded"
    over = client.post("/refunds", json={"transaction_id": txn, "items": [{"product_id": "NWO-LAMP-HD", "quantity": 1}]},
                       headers=h("nwo"))
    assert over.status_code == 422
    order = client.get(f"/orders/{txn}", headers=h("nwo")).json()
    assert {i["product_id"]: i["refunded_quantity"] for i in order["items"]}["NWO-LAMP-HD"] == 2


def test_app_flow_reconciles_against_ga4_source(client):
    """App orders are reconciled only against ga4_export rows; without them, recent orders are pending."""
    txn = client.post("/orders", json=ORDER, headers=h("nwo")).json()["transaction_id"]
    audit = {"event_name": "purchase", "transaction_id": txn, "session_id": "s-test-001", "attempt_number": 1,
             "delivery_status": "sent", "validation_outcome": "valid"}
    assert client.post("/event-audit", json=audit, headers=h("nwo")).status_code == 201
    run = client.post("/validation-runs", json={"advertiser_id": "northwind_outdoor", "analytics_source": "ga4_export"},
                      headers=h("agency")).json()
    assert run["summary"]["states"] == {"PENDING_EXPORT": 1}
    detail = client.get(f"/transactions/{txn}", params={"advertiser_id": "northwind_outdoor"}, headers=h("agency"))
    assert detail.status_code == 200
    assert detail.json()["event_audit"][0]["delivery_status"] == "sent"
    # Agency key for another advertiser cannot read it.
    assert client.get(f"/transactions/{txn}", params={"advertiser_id": "lumen_beauty"},
                      headers=h("agency")).status_code == 404


def test_fixture_validation_run_and_findings(client, tmp_path):
    write(generate(), tmp_path)
    with session_scope() as s:
        counts = import_fixtures(s, tmp_path, "northwind_outdoor")
    assert counts["orders"] == 334
    run = client.post("/validation-runs", json={"advertiser_id": "northwind_outdoor", "analytics_source": "fixture",
                                                "as_of": "2026-12-20T12:00:00Z"}, headers=h("agency"))
    assert run.status_code == 201
    summary = run.json()["summary"]
    assert summary["analytics_source"] == "fixture"
    assert summary["states"]["CONSENT_EXCLUDED"] == 27

    f = client.get("/findings", params={"advertiser_id": "northwind_outdoor", "label": "DUPLICATE_EMISSION"},
                   headers=h("agency")).json()
    assert len(f["findings"]) == 10
    first = f["findings"][0]
    assert first["rule_id"] == "ADS-001" and first["suggested_fix"]

    patched = client.patch(f"/findings/{first['id']}", json={"resolution_status": "acknowledged"}, headers=h("agency"))
    assert patched.json()["resolution_status"] == "acknowledged"
    assert client.patch(f"/findings/{first['id']}", json={"resolution_status": "resolved"},
                        headers={"X-API-Key": KEYS["lmb"]}).status_code == 403

    funnel = client.get("/reports/funnel", params={"advertiser_id": "northwind_outdoor"}, headers=h("agency")).json()
    assert funnel["is_synthetic"] is True
    steps = {s["event_name"]: s["events"] for s in funnel["steps"]}
    assert steps["view_item"] > steps["add_to_cart"] > steps["begin_checkout"] >= steps["purchase"] > 0

    rec = client.get("/reports/reconciliation", params={"advertiser_id": "northwind_outdoor", "state": "PENDING_EXPORT"},
                     headers=h("agency")).json()
    assert rec["total"] == 10

    daily = client.get("/reports/daily", params={"advertiser_id": "northwind_outdoor"}, headers=h("agency")).json()
    assert daily["reporting_timezone"] == "America/New_York"
    assert sum(d["orders"] for d in daily["days"]) == 334
    assert sum(d["states"].get("PENDING_EXPORT", 0) for d in daily["days"]) == 10
    assert sum(d["closed"] for d in daily["days"]) == 297
    assert client.get("/reports/daily", params={"advertiser_id": "lumen_beauty"},
                      headers=h("agency_nwo")).status_code == 404

    # Re-importing is idempotent for the fixture slice.
    with session_scope() as s:
        assert import_fixtures(s, tmp_path, "northwind_outdoor")["orders"] == 334
