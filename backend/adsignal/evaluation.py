"""Score detector output against the fixture ground truth.

Metrics reported:
* per-label precision / recall (labels = finding labels plus the
  CONSENT_EXCLUDED and PENDING_EXPORT states, which are expected outcomes
  rather than defects)
* false positives on clean controls
* reconciliation accuracy among eligible transactions (state == expected state)
* revenue discrepancy and runtime
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

from .reconciliation.types import ReconciliationOutput, State

STATE_LABELS = {State.CONSENT_EXCLUDED.value, State.PENDING_EXPORT.value}


def predicted_labels(outputs: Iterable[ReconciliationOutput]) -> dict[tuple[str, str], set[str]]:
    pred: dict[tuple[str, str], set[str]] = defaultdict(set)
    for out in outputs:
        for r in out.transactions:
            key = (r.advertiser_id, r.transaction_id)
            pred[key].update(r.finding_labels)
            if r.state.value in STATE_LABELS:
                pred[key].add(r.state.value)
    return pred


def evaluate(outputs: list[ReconciliationOutput], ground_truth: list[dict]) -> dict[str, Any]:
    pred = predicted_labels(outputs)
    states = {(r.advertiser_id, r.transaction_id): r for o in outputs for r in o.transactions}
    truth = {(g["advertiser_id"], g["transaction_id"]): g for g in ground_truth}

    labels = sorted({lbl for g in ground_truth for lbl in g["expected_labels"]}
                    | {lbl for s in pred.values() for lbl in s})
    per_label: dict[str, dict[str, Any]] = {}
    for lbl in labels:
        tp = fp = fn = 0
        for key in truth.keys() | pred.keys():
            expected = lbl in (truth.get(key, {}).get("expected_labels") or [])
            got = lbl in pred.get(key, set())
            tp += expected and got
            fp += got and not expected
            fn += expected and not got
        per_label[lbl] = {
            "support": tp + fn, "tp": tp, "fp": fp, "fn": fn,
            "precision": round(tp / (tp + fp), 4) if tp + fp else None,
            "recall": round(tp / (tp + fn), 4) if tp + fn else None,
        }

    clean = [k for k, g in truth.items() if g["fault"] is None]
    clean_fp = [{"advertiser_id": k[0], "transaction_id": k[1], "labels": sorted(pred[k])} for k in clean if pred.get(k)]

    eligible = [k for k, g in truth.items() if g["expected_state"] != State.CONSENT_EXCLUDED.value]
    correct = sum(1 for k in eligible if k in states and states[k].state.value == truth[k]["expected_state"])
    state_errors = [
        {"transaction_id": k[1], "expected": truth[k]["expected_state"],
         "got": states[k].state.value if k in states else None}
        for k in eligible if k not in states or states[k].state.value != truth[k]["expected_state"]
    ]

    tp_all = sum(v["tp"] for v in per_label.values())
    fp_all = sum(v["fp"] for v in per_label.values())
    fn_all = sum(v["fn"] for v in per_label.values())
    return {
        "sample": {
            "transactions": len(truth),
            "clean_controls": len(clean),
            "faulted": len(truth) - len(clean),
            "eligible": len(eligible),
            "by_fault": _count(g["fault"] or "clean" for g in truth.values()),
        },
        "detection": {
            "micro_precision": round(tp_all / (tp_all + fp_all), 4) if tp_all + fp_all else None,
            "micro_recall": round(tp_all / (tp_all + fn_all), 4) if tp_all + fn_all else None,
            "false_positive_count": fp_all,
            "per_label": per_label,
        },
        "clean_control_false_positives": clean_fp,
        "reconciliation_accuracy_eligible": round(correct / len(eligible), 4) if eligible else None,
        "state_errors": state_errors[:50],
        "revenue": {o.advertiser_id: o.summary["revenue"] for o in outputs},
        "runtime_ms": {o.advertiser_id: o.summary["runtime_ms"] for o in outputs},
    }


def _count(it: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for x in it:
        out[x] += 1
    return dict(sorted(out.items()))
