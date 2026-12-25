"""Transaction-level reconciliation between the order ledger and analytics.

Join key: (advertiser_id, transaction_id). Everything is computed in UTC.
The engine never reads the fault manifest; it infers problems from evidence.
"""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Iterable, Sequence

from ..config import AdvertiserConfig
from ..pricing import expected_value, money
from .rules import RULES
from .types import (
    AnalyticsEvent,
    AuditRecord,
    Expectation,
    Finding,
    Item,
    LedgerOrder,
    LedgerRefund,
    OrphanResult,
    ReconciliationOutput,
    State,
    TransactionResult,
    jsonable,
)

# When a transaction has several problems, the reported state is the first in this list.
STATE_PRECEDENCE = (State.CURRENCY_MISMATCH, State.VALUE_MISMATCH, State.DUPLICATE_EMISSION)


class TenantMismatchError(ValueError):
    """Raised when records from another advertiser are passed to a run."""


def _check_tenant(advertiser_id: str, records: Iterable, kind: str) -> None:
    for r in records:
        if r.advertiser_id != advertiser_id:
            raise TenantMismatchError(
                f"{kind} record for advertiser '{r.advertiser_id}' passed to run for '{advertiser_id}'"
            )


def _ref(kind: str, ident: str) -> dict[str, str]:
    return {"kind": kind, "id": ident}


def _finding(label: str, cfg: AdvertiserConfig, txn: str | None, *, evidence: dict, expected: dict,
             observed: dict, hypothesis: str, fix: str | None = None,
             refs: list[dict[str, str]] | None = None) -> Finding:
    rule = RULES[label]
    return Finding(
        rule_id=rule.rule_id,
        label=rule.label,
        severity=rule.severity,
        advertiser_id=cfg.advertiser_id,
        transaction_id=txn,
        title=rule.title,
        evidence=jsonable(evidence),
        expected=jsonable(expected),
        observed=jsonable(observed),
        root_cause_hypothesis=hypothesis,
        suggested_fix=fix or rule.default_fix,
        record_refs=refs or [],
    )


def _items_revenue(items: Sequence[Item]) -> Decimal | None:
    if not items or any(i.unit_price is None for i in items):
        return None
    return money(sum((i.unit_price * i.quantity for i in items), Decimal(0)))  # type: ignore[operator]


def _compare_amounts(cfg: AdvertiserConfig, order: LedgerOrder, obs: AnalyticsEvent) -> list[dict]:
    tol = cfg.measurement.amount_tolerance
    fields = cfg.measurement.compare_fields
    diffs: list[dict] = []

    def cmp(name: str, exp: Decimal, got: Decimal | None) -> None:
        if got is None:
            if exp != 0:
                diffs.append({"field": name, "expected": exp, "observed": None})
        elif abs(got - exp) > tol:
            diffs.append({"field": name, "expected": exp, "observed": got, "delta": money(got - exp)})

    if "value" in fields:
        cmp("value", expected_value(cfg, order.subtotal, order.tax, order.shipping), obs.value)
    if "tax" in fields:
        cmp("tax", order.tax, obs.tax)
    if "shipping" in fields:
        cmp("shipping", order.shipping, obs.shipping)
    if "items" in fields:
        ledger = {i.product_id: (i.quantity, i.unit_price) for i in order.items}
        seen = {i.product_id: (i.quantity, i.unit_price) for i in obs.items}
        for pid in sorted(set(ledger) | set(seen)):
            lq, lp = ledger.get(pid, (0, None))
            sq, sp = seen.get(pid, (0, None))
            price_off = lp is not None and sp is not None and abs(sp - lp) > tol
            if lq != sq or price_off:
                diffs.append({"field": f"items[{pid}]", "expected": {"quantity": lq, "price": lp},
                              "observed": {"quantity": sq, "price": sp}})
    return diffs


def _value_hypothesis(cfg: AdvertiserConfig, order: LedgerOrder, obs: AnalyticsEvent, diffs: list[dict]) -> str:
    tol = cfg.measurement.amount_tolerance
    fields = {d["field"] for d in diffs}
    parts: list[str] = []
    if obs.value is not None and "value" in fields:
        # Only non-zero components can explain a difference; check larger combinations first.
        nonzero = [(n, v) for n, v in (("tax", order.tax), ("shipping", order.shipping)) if v]
        combos = [nonzero[:k] for k in range(len(nonzero), -1, -1)] if len(nonzero) < 2 else \
            [nonzero, [nonzero[0]], [nonzero[1]], []]
        candidates = {}
        for combo in combos:
            name = "items subtotal" if not combo else (
                "order total (subtotal + tax + shipping)" if len(combo) == 2 else f"subtotal + {combo[0][0]}")
            candidates[name] = order.subtotal + sum((v for _, v in combo), Decimal(0))
        hits = [name for name, amt in candidates.items() if abs(obs.value - amt) <= tol]
        plan = "items subtotal" if cfg.measurement.value_definition == "items_subtotal" else "order total"
        if hits:
            parts.append(f"Observed value equals the {hits[0]}, but the measurement plan defines value as the {plan}.")
        else:
            parts.append(f"Observed value matches no ledger component; expected the {plan}.")
    if (obs.tax is not None and obs.shipping is not None and order.tax != order.shipping
            and abs(obs.tax - order.shipping) <= tol and abs(obs.shipping - order.tax) <= tol):
        parts.append("Tax and shipping values appear swapped in the tag mapping.")
    elif fields & {"tax", "shipping"} and not parts:
        parts.append("Tax or shipping is mapped to the wrong order field.")
    if any(f.startswith("items[") for f in fields):
        parts.append("Item quantities or prices in ecommerce.items differ from the ledger line items.")
    return " ".join(parts) or "Amounts differ from the ledger."


def reconcile(
    cfg: AdvertiserConfig,
    *,
    orders: Sequence[LedgerOrder],
    expectations: Sequence[Expectation],
    analytics: Sequence[AnalyticsEvent],
    audit: Sequence[AuditRecord],
    refunds: Sequence[LedgerRefund] = (),
    as_of: datetime,
) -> ReconciliationOutput:
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware (UTC)")
    started = time.perf_counter()
    adv = cfg.advertiser_id
    for records, kind in ((orders, "order"), (expectations, "expectation"), (analytics, "analytics"),
                          (audit, "audit"), (refunds, "refund")):
        _check_tenant(adv, records, kind)

    exp_by_txn = {e.transaction_id: e for e in expectations}
    order_ids = {o.transaction_id for o in orders}

    purchases_by_txn: dict[str, list[AnalyticsEvent]] = defaultdict(list)
    refunds_obs_by_txn: dict[str, list[AnalyticsEvent]] = defaultdict(list)
    orphan_events: list[AnalyticsEvent] = []
    for ev in sorted(analytics, key=lambda e: (e.event_time, e.event_id)):
        if ev.event_name == "purchase":
            if ev.transaction_id and ev.transaction_id in order_ids:
                purchases_by_txn[ev.transaction_id].append(ev)
            else:
                orphan_events.append(ev)
        elif ev.event_name == "refund" and ev.transaction_id:
            refunds_obs_by_txn[ev.transaction_id].append(ev)

    orphans_by_session: dict[str, list[AnalyticsEvent]] = defaultdict(list)
    for ev in orphan_events:
        if ev.session_id:
            orphans_by_session[ev.session_id].append(ev)

    audit_by_txn: dict[str, list[AuditRecord]] = defaultdict(list)
    for a in sorted(audit, key=lambda a: (a.attempted_at, a.attempt_number, a.audit_id)):
        if a.event_name == "purchase" and a.transaction_id:
            audit_by_txn[a.transaction_id].append(a)

    refunds_by_txn: dict[str, list[LedgerRefund]] = defaultdict(list)
    for rf in refunds:
        refunds_by_txn[rf.transaction_id].append(rf)

    results: list[TransactionResult] = []
    findings: list[Finding] = []
    linked: dict[str, str] = {}  # orphan event_id -> order transaction_id
    default_window = cfg.measurement.delivery_window_hours

    for order in sorted(orders, key=lambda o: (o.created_at, o.transaction_id)):
        txn = order.transaction_id
        exp = exp_by_txn.get(txn)
        tx_findings: list[Finding] = []
        if exp is None:
            tx_findings.append(_finding(
                "EXPECTATION_MISSING", cfg, txn, evidence={"order_created_at": order.created_at},
                expected={"measurement_expectation": "present"}, observed={"measurement_expectation": None},
                hypothesis="The order write path did not record consent eligibility for this transaction.",
                refs=[_ref("order", txn)]))
        eligible = exp.consent_eligible if exp else True
        window_h = (exp.window_hours if exp and exp.window_hours else None) or default_window
        closes = order.created_at + timedelta(hours=window_h)
        obs = purchases_by_txn.get(txn, [])
        attempts = audit_by_txn.get(txn, [])
        sent = [a for a in attempts if a.delivery_status == "sent"]
        exp_value = expected_value(cfg, order.subtotal, order.tax, order.shipping)
        flagged: set[State] = set()
        linked_orphan: str | None = None
        refs = [_ref("order", txn)] + [_ref("analytics_event", e.event_id) for e in obs] + \
            [_ref("event_audit", a.audit_id) for a in attempts]

        # Contract violations detected before delivery are reported regardless of export state.
        invalid = [a for a in attempts if a.validation_outcome == "invalid"]
        missing_currency_attempts = [a for a in invalid if "missing_currency" in a.validation_errors]
        missing_currency_obs = [e for e in obs if e.currency is None and e.value is not None]
        if eligible and (invalid or missing_currency_obs):
            errors = sorted({err for a in invalid for err in a.validation_errors}
                            | ({"missing_currency"} if missing_currency_obs else set()))
            tx_findings.append(_finding(
                "INVALID_REVENUE_EVENT", cfg, txn,
                evidence={"invalid_attempt_ids": [a.audit_id for a in invalid], "validation_errors": errors,
                          "analytics_events_without_currency": [e.event_id for e in missing_currency_obs]},
                expected={"currency": order.currency}, observed={"currency": None if (missing_currency_attempts or missing_currency_obs) else "present"},
                hypothesis="The purchase payload was built without a currency field, so GA4 cannot attribute "
                           "revenue to this event." if "missing_currency" in errors else
                           f"The purchase payload failed contract validation: {', '.join(errors)}.",
                refs=refs))
            if "missing_currency" in errors:
                flagged.add(State.CURRENCY_MISMATCH)

        if not eligible:
            state = State.CONSENT_EXCLUDED
            if obs or sent:
                tx_findings.append(_finding(
                    "CONSENT_VIOLATION", cfg, txn,
                    evidence={"analytics_event_ids": [e.event_id for e in obs],
                              "sent_attempt_ids": [a.audit_id for a in sent]},
                    expected={"analytics_collection": "none (consent denied)"},
                    observed={"analytics_events": len(obs), "sent_attempts": len(sent)},
                    hypothesis="Analytics tags fired even though the user declined analytics consent.",
                    refs=refs))
        elif obs:
            first = obs[0]
            if first.currency is not None and first.currency != order.currency:
                flagged.add(State.CURRENCY_MISMATCH)
                tx_findings.append(_finding(
                    "CURRENCY_MISMATCH", cfg, txn, evidence={"analytics_event_id": first.event_id},
                    expected={"currency": order.currency}, observed={"currency": first.currency},
                    hypothesis=f"Currency is hard-coded or defaulted to {first.currency} instead of the order currency.",
                    refs=refs))
            diffs = _compare_amounts(cfg, order, first)
            if diffs:
                flagged.add(State.VALUE_MISMATCH)
                tx_findings.append(_finding(
                    "VALUE_MISMATCH", cfg, txn,
                    evidence={"analytics_event_id": first.event_id, "differing_fields": diffs,
                              "value_definition": cfg.measurement.value_definition},
                    expected={d["field"]: d["expected"] for d in diffs},
                    observed={d["field"]: d["observed"] for d in diffs},
                    hypothesis=_value_hypothesis(cfg, order, first, diffs), refs=refs))
            if len(sent) >= 2 or len(obs) >= 2:
                flagged.add(State.DUPLICATE_EMISSION)
                tx_findings.append(_finding(
                    "DUPLICATE_EMISSION", cfg, txn,
                    evidence={"sent_attempts": [{"audit_id": a.audit_id, "attempt_number": a.attempt_number,
                                                 "attempted_at": a.attempted_at} for a in sent],
                              "analytics_event_ids": [e.event_id for e in obs]},
                    expected={"purchase_emissions": 1},
                    observed={"sent_attempts": len(sent), "analytics_purchase_rows": len(obs)},
                    hypothesis="The confirmation page re-emitted purchase on reload; the per-transaction "
                               "send guard is missing or not checked."
                    + (" Analytics deduplicated the repeat, so totals look correct, but the defect remains."
                       if len(obs) == 1 else ""),
                    refs=refs))
            if not order.campaign.is_empty and order.campaign.normalized() != first.campaign.normalized():
                tx_findings.append(_finding(
                    "CAMPAIGN_CONTEXT_LOST", cfg, txn, evidence={"analytics_event_id": first.event_id},
                    expected={"source": order.campaign.source, "medium": order.campaign.medium,
                              "campaign": order.campaign.campaign},
                    observed={"source": first.campaign.source, "medium": first.campaign.medium,
                              "campaign": first.campaign.campaign},
                    hypothesis="Landing UTM context was captured in the ledger but the purchase event carried "
                               "different or empty campaign fields, consistent with reading UTM from the "
                               "confirmation URL.",
                    refs=refs))
            state = next((s for s in STATE_PRECEDENCE if s in flagged), State.MATCHED)
        else:
            candidates = [
                e for e in orphans_by_session.get(order.session_id or "", [])
                if e.event_id not in linked and abs(e.event_time - order.created_at) <= timedelta(hours=window_h)
            ] if order.session_id else []
            if candidates:
                orphan = candidates[0]
                linked[orphan.event_id] = txn
                linked_orphan = orphan.event_id
                tx_findings.append(_finding(
                    "TRANSACTION_ID_MISMATCH", cfg, txn,
                    evidence={"orphan_event_id": orphan.event_id, "shared_session_id": order.session_id,
                              "seconds_between_order_and_event": int((orphan.event_time - order.created_at).total_seconds())},
                    expected={"transaction_id": txn}, observed={"transaction_id": orphan.transaction_id},
                    hypothesis="A purchase from the same session arrived under a different transaction ID, so "
                               "the order looks missing and the event looks orphaned. The tag likely reads "
                               "a different variable than the ledger ID.",
                    refs=refs + [_ref("analytics_event", orphan.event_id)]))
            if as_of < closes:
                state = State.PENDING_EXPORT
            else:
                state = State.MISSING_AFTER_WINDOW
                if not linked_orphan and not missing_currency_attempts:
                    if sent:
                        tx_findings.append(_finding(
                            "COLLECTION_GAP", cfg, txn,
                            evidence={"sent_attempt_ids": [a.audit_id for a in sent], "window_closed_at": closes},
                            expected={"analytics_purchase_rows": 1}, observed={"analytics_purchase_rows": 0},
                            hypothesis="The browser reports sending the purchase, but no row reached the export "
                                       "within the delivery window.",
                            refs=refs))
                    else:
                        tx_findings.append(_finding(
                            "MISSING_PURCHASE_TAG", cfg, txn,
                            evidence={"audit_attempts": len(attempts), "window_closed_at": closes,
                                      "order_status": order.status},
                            expected={"purchase_emissions": 1}, observed={"purchase_emissions": 0},
                            hypothesis="Checkout completed in the ledger but no purchase emission was attempted, "
                                       "which points to a tag trigger that did not fire.",
                            refs=refs))

        # Refunds: never turn a refunded order into a "lost purchase".
        for rf in refunds_by_txn.get(txn, []):
            if eligible and as_of >= rf.created_at + timedelta(hours=window_h) and not refunds_obs_by_txn.get(txn):
                tx_findings.append(_finding(
                    "REFUND_NOT_OBSERVED", cfg, txn, evidence={"refund_id": rf.refund_id},
                    expected={"refund_event": True, "amount": rf.amount}, observed={"refund_event": False},
                    hypothesis="The refund flow updates the ledger but does not emit a GA4 refund event.",
                    refs=[_ref("refund", rf.refund_id), _ref("order", txn)]))

        findings.extend(tx_findings)
        first_obs = obs[0] if obs else None
        results.append(TransactionResult(
            advertiser_id=adv, transaction_id=txn, state=state, consent_eligible=eligible,
            created_at=order.created_at, window_closes_at=closes, currency=order.currency,
            expected_value=exp_value, observed_value=first_obs.value if first_obs else None,
            observed_currency=first_obs.currency if first_obs else None,
            ledger_product_revenue=order.subtotal,
            observed_product_revenue=_items_revenue(first_obs.items) if first_obs else None,
            analytics_event_ids=[e.event_id for e in obs],
            finding_labels=sorted({f.label for f in tx_findings}),
            linked_orphan_event_id=linked_orphan,
        ))

    orphans: list[OrphanResult] = []
    for ev in orphan_events:
        orphans.append(OrphanResult(
            advertiser_id=adv, event_id=ev.event_id, transaction_id=ev.transaction_id, event_time=ev.event_time,
            value=ev.value, currency=ev.currency, session_id=ev.session_id,
            linked_transaction_id=linked.get(ev.event_id)))
        if ev.event_id not in linked:
            findings.append(_finding(
                "ORPHAN_EVENT", cfg, ev.transaction_id,
                evidence={"analytics_event_id": ev.event_id, "session_id": ev.session_id, "source": ev.source},
                expected={"transaction_id": "a ledger transaction for this advertiser"},
                observed={"transaction_id": ev.transaction_id, "value": ev.value, "currency": ev.currency},
                hypothesis="Analytics recorded a purchase for which no test order exists; possible stray test "
                           "traffic, a different environment, or an ID mapping defect without a linkable session.",
                refs=[_ref("analytics_event", ev.event_id)]))

    summary = summarize(cfg, results, orphans, findings, refunds, refunds_obs_by_txn)
    summary["runtime_ms"] = round((time.perf_counter() - started) * 1000, 2)
    return ReconciliationOutput(adv, as_of, results, orphans, findings, summary)


def summarize(cfg: AdvertiserConfig, results: list[TransactionResult], orphans: list[OrphanResult],
              findings: list[Finding], refunds: Sequence[LedgerRefund],
              refunds_obs_by_txn: dict[str, list[AnalyticsEvent]]) -> dict:
    states = Counter(r.state.value for r in results)
    eligible = [r for r in results if r.consent_eligible]
    closed = [r for r in eligible if r.state != State.PENDING_EXPORT]
    observed = [r for r in eligible if r.analytics_event_ids]
    exp_value = sum((r.expected_value for r in closed), Decimal(0))
    obs_value = sum((r.observed_value or Decimal(0) for r in closed), Decimal(0))
    ledger_prod = sum((r.ledger_product_revenue for r in closed), Decimal(0))
    obs_prod = sum((r.observed_product_revenue or Decimal(0) for r in closed), Decimal(0))
    refund_amount = sum((r.amount for r in refunds), Decimal(0))
    return jsonable({
        "advertiser_id": cfg.advertiser_id,
        "config_version": cfg.config_version,
        "currency": cfg.currency,
        "value_definition": cfg.measurement.value_definition,
        "delivery_window_hours": cfg.measurement.delivery_window_hours,
        "transactions_total": len(results),
        "eligible_transactions": len(eligible),
        "eligible_window_closed": len(closed),
        "observed_eligible_transactions": len(observed),
        "states": dict(sorted(states.items())),
        "orphan_events": len(orphans),
        "orphan_events_linked": sum(1 for o in orphans if o.linked_transaction_id),
        "revenue": {
            "expected_value": money(exp_value),
            "observed_value": money(obs_value),
            "value_discrepancy": money(obs_value - exp_value),
            "ledger_product_revenue": money(ledger_prod),
            "observed_product_revenue": money(obs_prod),
            "product_revenue_discrepancy": money(obs_prod - ledger_prod),
            "basis": "eligible transactions whose delivery window has closed; first analytics row per transaction",
        },
        "refunds": {
            "ledger_count": len(refunds),
            "ledger_amount": money(refund_amount),
            "observed_count": sum(len(v) for v in refunds_obs_by_txn.values()),
        },
        "findings_by_severity": dict(sorted(Counter(f.severity.value for f in findings).items())),
        "findings_by_label": dict(sorted(Counter(f.label for f in findings).items())),
    })
