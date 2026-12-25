"""Deterministic synthetic dataset with injected measurement faults.

Every record produced here is synthetic and labeled ``source="fixture"``.
The ground truth (which fault was injected where) is written to a separate
``_ground_truth`` directory that the reconciliation engine never reads.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from ..config import REPO_ROOT, AdvertiserConfig, advertisers
from ..normalize import parse_ts
from ..pricing import expected_value, money, price_order
from ..reconciliation.types import jsonable

DEFAULT_MANIFEST = REPO_ROOT / "fixtures" / "fault_manifest.yaml"
DEFAULT_OUT = REPO_ROOT / "fixtures" / "generated"

CAMPAIGNS = [
    ("google", "cpc", "{adv}_brand_search"),
    ("google", "cpc", "{adv}_pmax_q4"),
    ("newsletter", "email", "dec_gift_guide"),
    ("facebook", "paid_social", "retargeting_q4"),
]


@dataclass
class AdvertiserDataset:
    advertiser_id: str
    orders: list[dict] = field(default_factory=list)
    expectations: list[dict] = field(default_factory=list)
    refunds: list[dict] = field(default_factory=list)
    analytics: list[dict] = field(default_factory=list)
    analytics_late: list[dict] = field(default_factory=list)  # delayed batch, loaded after as_of
    audit: list[dict] = field(default_factory=list)
    ground_truth: list[dict] = field(default_factory=list)


@dataclass
class Dataset:
    manifest: dict[str, Any]
    as_of: datetime
    by_advertiser: dict[str, AdvertiserDataset]


def load_manifest(path: Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        m = yaml.safe_load(fh)
    total_rate = sum(f["rate"] for f in m["faults"].values())
    if total_rate >= 1:
        raise ValueError("fault rates must sum to less than 1 so clean controls remain")
    return m


class _Gen:
    def __init__(self, cfg: AdvertiserConfig, rng: random.Random, as_of: datetime, manifest: dict):
        self.cfg, self.rng, self.as_of, self.m = cfg, rng, as_of, manifest
        self.ds = AdvertiserDataset(cfg.advertiser_id)
        self._event_seq = 0
        self._audit_seq = 0
        self._used_ids: set[str] = set()

    # ---- id helpers -------------------------------------------------------------
    def txn_id(self) -> str:
        while True:
            t = f"{self.cfg.transaction_prefix}-{self.rng.getrandbits(40):010X}"
            if t not in self._used_ids:
                self._used_ids.add(t)
                return t

    def event_id(self) -> str:
        self._event_seq += 1
        return f"fx:{self.cfg.advertiser_id}:{self._event_seq:06d}"

    def audit_id(self) -> str:
        self._audit_seq += 1
        return f"au:{self.cfg.advertiser_id}:{self._audit_seq:06d}"

    # ---- record builders -------------------------------------------------------
    def pick_items(self, need_shipping: bool = False) -> list[tuple[str, int]]:
        catalog = list(self.cfg.catalog)
        if need_shipping and self.cfg.pricing.free_shipping_over is not None:
            cheap = sorted(catalog, key=lambda p: p.price)[0]
            return [(cheap.product_id, 1)]
        chosen = self.rng.sample(catalog, k=self.rng.randint(1, min(3, len(catalog))))
        return [(p.product_id, self.rng.choice([1, 1, 1, 2])) for p in chosen]

    def campaign(self) -> dict | None:
        src, med, name = self.rng.choice(CAMPAIGNS)
        return {"source": src, "medium": med, "campaign": name.format(adv=self.cfg.advertiser_id)}

    def analytics_event(self, name: str, at: datetime, session: str, **kw: Any) -> dict:
        return jsonable({"event_id": self.event_id(), "event_name": name, "event_time": at,
                         "source": "fixture", "session_id": session, **kw})

    def audit(self, at: datetime, txn: str | None, session: str, attempt: int,
              status: str = "sent", errors: tuple[str, ...] = ()) -> dict:
        return jsonable({"audit_id": self.audit_id(), "event_name": "purchase", "transaction_id": txn,
                         "session_id": session, "attempted_at": at, "attempt_number": attempt,
                         "delivery_status": status, "validation_outcome": "invalid" if errors else "valid",
                         "validation_errors": list(errors)})

    # ---- main ------------------------------------------------------------------
    def build(self, n_orders: int) -> AdvertiserDataset:
        faults = self.m["faults"]
        plan: list[str | None] = []
        for name, spec in faults.items():
            plan += [name] * round(spec["rate"] * n_orders)
        plan += [None] * (n_orders - len(plan))
        self.rng.shuffle(plan)
        windows = self.cfg.measurement.delivery_window_hours

        for fault in plan:
            self.one_order(fault, windows)

        # Browsing sessions that never purchase, for realistic funnel counts.
        for _ in range(n_orders):
            session = f"s-{self.rng.getrandbits(48):012x}"
            at = self.as_of - timedelta(hours=self.rng.uniform(6, 24 * 30))
            product = self.rng.choice(self.cfg.catalog)
            item = [{"product_id": product.product_id, "quantity": 1, "unit_price": product.price}]
            self.ds.analytics.append(self.analytics_event("view_item", at, session, currency=self.cfg.currency,
                                                          value=product.price, items=item))
            if self.rng.random() < 0.35:
                self.ds.analytics.append(self.analytics_event("add_to_cart", at + timedelta(seconds=40), session,
                                                              currency=self.cfg.currency, value=product.price,
                                                              items=item))
        return self.ds

    def one_order(self, fault: str | None, window_h: int) -> None:
        cfg, rng = self.cfg, self.rng
        txn = self.txn_id()
        session = f"s-{rng.getrandbits(48):012x}"
        if fault == "export_delayed":
            created = self.as_of - timedelta(hours=rng.uniform(1, window_h - 2))
        else:
            created = self.as_of - timedelta(hours=rng.uniform(window_h + 24, 24 * 30))
        created = created.replace(microsecond=0)
        need_shipping = fault == "incorrect_revenue" and cfg.measurement.value_definition == "order_total"
        priced = price_order(cfg, self.pick_items(need_shipping=need_shipping))
        campaign = self.campaign() if (fault == "lost_campaign_context" or rng.random() < self.m["campaign_entry_rate"]) else None
        consent = fault != "consent_denied"

        items = [{"product_id": li.product_id, "quantity": li.quantity, "unit_price": li.unit_price} for li in priced.lines]
        self.ds.orders.append(jsonable({
            "transaction_id": txn, "created_at": created, "subtotal": priced.subtotal, "tax": priced.tax,
            "shipping": priced.shipping, "currency": cfg.currency, "status": "confirmed", "items": items,
            "session_id": session, "campaign": campaign or {},
        }))
        self.ds.expectations.append({"transaction_id": txn, "consent_eligible": consent,
                                     "expected_event": "purchase", "window_hours": window_h})
        spec = self.m["faults"].get(fault) if fault else None
        self.ds.ground_truth.append({
            "advertiser_id": cfg.advertiser_id, "transaction_id": txn, "fault": fault,
            "expected_labels": [spec["expected_label"]] if spec else [],
            "expected_state": spec["expected_state"] if spec else "MATCHED",
        })
        if not consent:
            return  # Basic consent mode: nothing is collected or emitted.

        # Funnel events leading up to the purchase.
        t0 = created - timedelta(minutes=rng.randint(3, 25))
        for i, name in enumerate(("view_item", "add_to_cart", "begin_checkout")):
            self.ds.analytics.append(self.analytics_event(
                name, t0 + timedelta(minutes=i), session, currency=cfg.currency, value=priced.subtotal,
                items=items, campaign=campaign or {}))

        if fault == "missing_tag_trigger":
            return

        purchase_at = created + timedelta(seconds=rng.randint(2, 20))
        value = expected_value(cfg, priced.subtotal, priced.tax, priced.shipping)
        payload: dict[str, Any] = {
            "transaction_id": txn, "value": value, "tax": priced.tax, "shipping": priced.shipping,
            "currency": cfg.currency, "items": items, "campaign": campaign or {},
        }
        errors: tuple[str, ...] = ()
        if fault == "missing_currency":
            payload["currency"] = None
            errors = ("missing_currency",)
        elif fault == "wrong_transaction_id":
            payload["transaction_id"] = txn.split("-", 1)[1]
        elif fault == "lost_campaign_context":
            payload["campaign"] = {}
        elif fault == "incorrect_revenue":
            if cfg.measurement.value_definition == "order_total":
                payload["value"] = priced.subtotal  # forgot shipping
            elif priced.tax != priced.shipping and rng.random() < 0.5:
                payload["tax"], payload["shipping"] = priced.shipping, priced.tax
            else:
                payload["value"] = money(priced.subtotal + priced.tax + priced.shipping)

        self.ds.audit.append(self.audit(purchase_at, payload["transaction_id"], session, 1, errors=errors))
        row = self.analytics_event("purchase", purchase_at, session, **payload)
        if fault == "export_delayed":
            self.ds.analytics_late.append(row)
            return
        self.ds.analytics.append(row)

        if fault == "duplicate_purchase":
            again = purchase_at + timedelta(seconds=rng.randint(30, 600))
            self.ds.audit.append(self.audit(again, txn, session, 2))
            if rng.random() < 0.5:  # sometimes analytics deduplicates, sometimes it does not
                self.ds.analytics.append(self.analytics_event("purchase", again, session, **payload))
        elif fault is None and rng.random() < 0.15:
            # Clean reload: guard works, so the repeat is recorded but suppressed.
            again = purchase_at + timedelta(seconds=rng.randint(30, 600))
            self.ds.audit.append(self.audit(again, txn, session, 2, status="suppressed_duplicate"))

        if fault is None and rng.random() < self.m["refund_rate"]:
            line = rng.choice(items)
            refund_at = (created + timedelta(days=rng.uniform(1, 3))).replace(microsecond=0)
            if refund_at < self.as_of:
                amount = money(Decimal(line["unit_price"]))
                refund_id = f"RF-{txn}"
                self.ds.refunds.append(jsonable({
                    "refund_id": refund_id, "transaction_id": txn, "amount": amount, "created_at": refund_at,
                    "items": [{"product_id": line["product_id"], "quantity": 1, "unit_price": line["unit_price"]}],
                }))
                self.ds.analytics.append(self.analytics_event(
                    "refund", refund_at + timedelta(seconds=5), session, transaction_id=txn, value=amount,
                    currency=cfg.currency,
                    items=[{"product_id": line["product_id"], "quantity": 1, "unit_price": line["unit_price"]}]))


def generate(manifest: dict | None = None, configs: dict[str, AdvertiserConfig] | None = None) -> Dataset:
    manifest = manifest or load_manifest()
    configs = configs or advertisers()
    rng = random.Random(manifest["seed"])
    as_of = parse_ts(manifest["as_of"])
    ids = manifest["advertisers"]
    total = manifest["total_transactions"]
    per = [total // len(ids) + (1 if i < total % len(ids) else 0) for i in range(len(ids))]
    out = {}
    for adv, n in zip(ids, per):
        out[adv] = _Gen(configs[adv], random.Random(rng.getrandbits(64)), as_of, manifest).build(n)
    return Dataset(manifest, as_of, out)


def write(ds: Dataset, out_dir: Path = DEFAULT_OUT) -> Path:
    for sub in ("ledger", "analytics", "analytics_late", "audit", "_ground_truth"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)
    for adv, d in ds.by_advertiser.items():
        (out_dir / "ledger" / f"{adv}.json").write_text(json.dumps(
            {"advertiser_id": adv, "source": "fixture", "orders": d.orders,
             "expectations": d.expectations, "refunds": d.refunds}, indent=1))
        for name, rows in (("analytics", d.analytics), ("analytics_late", d.analytics_late), ("audit", d.audit)):
            with (out_dir / name / f"{adv}.jsonl").open("w") as fh:
                for r in rows:
                    fh.write(json.dumps(r) + "\n")
    truth = [gt for d in ds.by_advertiser.values() for gt in d.ground_truth]
    (out_dir / "_ground_truth" / "labels.json").write_text(json.dumps(
        {"manifest_version": ds.manifest["manifest_version"], "seed": ds.manifest["seed"],
         "as_of": ds.manifest["as_of"], "labels": truth}, indent=1))
    (out_dir / "README.txt").write_text(
        "SYNTHETIC FIXTURE DATA generated by adsignal.fixtures.generator. Not GA4 data.\n"
        "_ground_truth/ is for evaluation only and must never be passed to the detector.\n")
    return out_dir
