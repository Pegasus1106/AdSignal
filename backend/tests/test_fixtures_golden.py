"""Offline evaluation on the deterministic 1,000-transaction synthetic dataset.

Golden expectations in golden/expected_fixture_summary.json pin counts, amounts,
exclusions, and classifications. If you change the generator or manifest on
purpose, regenerate with:  python -m tests.regenerate_golden
"""

import json
from pathlib import Path

import pytest

from adsignal.config import advertisers
from adsignal.evaluation import evaluate
from adsignal.fixtures.generator import generate, write
from adsignal.fixtures.loader import inputs_from_dicts, inputs_from_dir
from adsignal.reconciliation import State, reconcile

GOLDEN = Path(__file__).parent / "golden" / "expected_fixture_summary.json"


def _run(ds, include_late=False, as_of=None):
    outs = []
    for adv, d in ds.by_advertiser.items():
        analytics = d.analytics + (d.analytics_late if include_late else [])
        i = inputs_from_dicts(adv, {"orders": d.orders, "expectations": d.expectations, "refunds": d.refunds},
                              analytics, d.audit)
        outs.append(reconcile(advertisers()[adv], orders=i.orders, expectations=i.expectations,
                              analytics=i.analytics, audit=i.audit, refunds=i.refunds, as_of=as_of or ds.as_of))
    return outs


@pytest.fixture(scope="module")
def dataset():
    return generate()


@pytest.fixture(scope="module")
def outputs(dataset):
    return _run(dataset)


def golden_snapshot(dataset, outputs) -> dict:
    return {
        o.advertiser_id: {k: o.summary[k] for k in ("transactions_total", "eligible_transactions",
                                                    "eligible_window_closed", "states", "orphan_events",
                                                    "orphan_events_linked", "revenue", "refunds",
                                                    "findings_by_label", "findings_by_severity")}
        for o in outputs
    }


def test_dataset_size_and_determinism(dataset):
    assert sum(len(d.orders) for d in dataset.by_advertiser.values()) == 1000
    again = generate()
    for adv in dataset.by_advertiser:
        assert again.by_advertiser[adv].orders == dataset.by_advertiser[adv].orders
        assert again.by_advertiser[adv].analytics == dataset.by_advertiser[adv].analytics


def test_all_fixture_analytics_labeled_synthetic(dataset):
    for d in dataset.by_advertiser.values():
        assert {r["source"] for r in d.analytics + d.analytics_late} == {"fixture"}


def test_transaction_ids_globally_unique(dataset):
    ids = [o["transaction_id"] for d in dataset.by_advertiser.values() for o in d.orders]
    assert len(ids) == len(set(ids))


def test_detector_scores(dataset, outputs):
    truth = [g for d in dataset.by_advertiser.values() for g in d.ground_truth]
    r = evaluate(outputs, truth)
    assert r["sample"]["faulted"] >= 8 * 20
    assert len(r["sample"]["by_fault"]) == 9  # eight fault classes plus clean controls
    assert r["clean_control_false_positives"] == []
    assert r["detection"]["false_positive_count"] == 0
    for label, m in r["detection"]["per_label"].items():
        assert m["precision"] == 1.0 and m["recall"] == 1.0, label
    assert r["reconciliation_accuracy_eligible"] == 1.0


def test_golden_expectations(dataset, outputs):
    assert golden_snapshot(dataset, outputs) == json.loads(GOLDEN.read_text())


def test_late_batch_moves_pending_to_matched(dataset):
    before = _run(dataset)
    assert sum(o.summary["states"].get("PENDING_EXPORT", 0) for o in before) == 30
    late = _run(dataset, include_late=True)
    for o in late:
        assert "PENDING_EXPORT" not in o.summary["states"]
    from datetime import timedelta

    after = _run(dataset, include_late=True, as_of=dataset.as_of + timedelta(days=5))
    for o in after:
        assert "PENDING_EXPORT" not in o.summary["states"]
    # No consent-excluded transaction ever turns into a missing one.
    for o in after:
        for t in o.transactions:
            if not t.consent_eligible:
                assert t.state == State.CONSENT_EXCLUDED


def test_detector_reads_only_observable_files(dataset, tmp_path):
    """The on-disk loader works without the ground truth directory present."""
    write(dataset, tmp_path)
    import shutil

    shutil.rmtree(tmp_path / "_ground_truth")
    for adv in dataset.by_advertiser:
        inp = inputs_from_dir(tmp_path, adv)
        assert len(inp.orders) == len(dataset.by_advertiser[adv].orders)
