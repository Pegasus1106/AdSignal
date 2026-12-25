"""Hand-written reconciliation scenarios with explicit expectations."""

from datetime import timedelta
from decimal import Decimal as D

import pytest

from adsignal.config import advertisers
from adsignal.reconciliation import State, TenantMismatchError
from adsignal.reconciliation.types import Campaign, Item

from .helpers import AS_OF, attempt, expectation, only, order, purchase, refund, run


def labels(out):
    return sorted(f.label for f in out.findings)


def test_clean_match():
    out = run([order()], analytics=[purchase()], audit=[attempt()])
    r = only(out)
    assert r.state == State.MATCHED
    assert out.findings == []
    assert r.expected_value == D("223.00") and r.observed_value == D("223.00")


def test_suppressed_reload_is_not_a_duplicate():
    out = run([order()], analytics=[purchase()],
              audit=[attempt(), attempt(aid="a2", n=2, status="suppressed_duplicate")])
    assert only(out).state == State.MATCHED and out.findings == []


def test_duplicate_emission_even_when_analytics_deduplicates():
    out = run([order()], analytics=[purchase()], audit=[attempt(), attempt(aid="a2", n=2)])
    assert only(out).state == State.DUPLICATE_EMISSION
    f = out.findings[0]
    assert f.label == "DUPLICATE_EMISSION" and f.rule_id == "ADS-001"
    assert [a["audit_id"] for a in f.evidence["sent_attempts"]] == ["a1", "a2"]
    assert "deduplicated" in f.root_cause_hypothesis


def test_duplicate_rows_in_analytics():
    out = run([order()], analytics=[purchase(), purchase(eid="e2", hours_ago=199.8)], audit=[attempt()])
    assert only(out).state == State.DUPLICATE_EMISSION


def test_consent_denied_is_excluded_not_missing():
    out = run([order()], expectations=[expectation(eligible=False)])
    r = only(out)
    assert r.state == State.CONSENT_EXCLUDED
    assert out.findings == []
    assert out.summary["eligible_transactions"] == 0


def test_consent_denied_but_collected_is_a_violation():
    out = run([order()], expectations=[expectation(eligible=False)], analytics=[purchase()])
    assert only(out).state == State.CONSENT_EXCLUDED
    assert labels(out) == ["CONSENT_VIOLATION"]


def test_pending_inside_window_then_matched_after_late_batch():
    o = order(hours_ago=10)
    first = run([o], audit=[attempt(hours_ago=9.9)])
    assert only(first).state == State.PENDING_EXPORT and first.findings == []
    later = run([o], analytics=[purchase(hours_ago=9.9)], audit=[attempt(hours_ago=9.9)],
                as_of=AS_OF + timedelta(hours=30))
    assert only(later).state == State.MATCHED


def test_missing_after_window_without_any_attempt_is_missing_tag():
    out = run([order()])
    assert only(out).state == State.MISSING_AFTER_WINDOW
    assert labels(out) == ["MISSING_PURCHASE_TAG"]


def test_missing_after_window_with_sent_attempt_is_collection_gap():
    out = run([order()], audit=[attempt()])
    assert labels(out) == ["COLLECTION_GAP"]


def test_window_boundary_is_inclusive_at_close():
    # Window is 72h for this advertiser: exactly at close the order is no longer pending.
    out = run([order(hours_ago=72)])
    assert only(out).state == State.MISSING_AFTER_WINDOW
    out = run([order(hours_ago=71.99)])
    assert only(out).state == State.PENDING_EXPORT


def test_missing_currency_detected_before_delivery():
    out = run([order()], analytics=[purchase(currency=None)], audit=[attempt(errors=("missing_currency",))])
    assert only(out).state == State.CURRENCY_MISMATCH
    assert labels(out) == ["INVALID_REVENUE_EVENT"]


def test_wrong_currency():
    out = run([order()], analytics=[purchase(currency="EUR")], audit=[attempt()])
    assert only(out).state == State.CURRENCY_MISMATCH
    assert labels(out) == ["CURRENCY_MISMATCH"]


def test_value_includes_tax_and_shipping():
    out = run([order()], analytics=[purchase(value="240.84")], audit=[attempt()])
    assert only(out).state == State.VALUE_MISMATCH
    f = out.findings[0]
    assert f.expected == {"value": "223.00"} and f.observed == {"value": "240.84"}
    assert "equals the subtotal + tax" in f.root_cause_hypothesis


def test_tax_shipping_swapped():
    o = order(subtotal="34.00", tax="2.72", shipping="6.95", items=(Item("NWO-LAMP-HD", 1, D("34.00")),))
    p = purchase(value="34.00", tax="6.95", shipping="2.72", items=(Item("NWO-LAMP-HD", 1, D("34.00")),))
    out = run([o], analytics=[p], audit=[attempt()])
    f = out.findings[0]
    assert f.label == "VALUE_MISMATCH"
    assert set(f.expected) == {"tax", "shipping"}
    assert "swapped" in f.root_cause_hypothesis


def test_item_quantity_mismatch():
    p = purchase(items=(Item("NWO-TENT-2P", 2, D("189.00")), Item("NWO-LAMP-HD", 1, D("34.00"))))
    out = run([order()], analytics=[p], audit=[attempt()])
    assert "items[NWO-TENT-2P]" in out.findings[0].expected


def test_tolerance_allows_one_cent():
    out = run([order()], analytics=[purchase(value="223.01")], audit=[attempt()])
    assert only(out).state == State.MATCHED


def test_order_total_value_definition():
    cfg = advertisers()["kestrel_books"]
    items = (Item("KSB-9780000000055", 1, D("9.99")),)
    o = order("KSB-1", adv="kestrel_books", currency="GBP", subtotal="9.99", tax="0.00", shipping="3.49", items=items)
    good = purchase("KSB-1", adv="kestrel_books", currency="GBP", value="13.48", tax="0.00", shipping="3.49", items=items)
    out = run([o], analytics=[good], cfg=cfg)
    assert only(out).state == State.MATCHED
    bad = purchase("KSB-1", adv="kestrel_books", currency="GBP", value="9.99", tax="0.00", shipping="3.49", items=items)
    out = run([o], analytics=[bad], cfg=cfg)
    assert only(out).state == State.VALUE_MISMATCH
    assert "equals the items subtotal" in out.findings[0].root_cause_hypothesis


def test_transaction_id_mismatch_links_orphan_by_session():
    out = run([order()], analytics=[purchase(txn="AAA")], audit=[attempt(txn="AAA")])
    r = only(out)
    assert r.state == State.MISSING_AFTER_WINDOW
    assert r.linked_orphan_event_id == "e1"
    assert labels(out) == ["TRANSACTION_ID_MISMATCH"]
    assert out.orphans[0].linked_transaction_id == "NWO-AAA"


def test_unlinked_orphan():
    out = run([], analytics=[purchase(txn="NWO-ZZZ", session="other")])
    assert labels(out) == ["ORPHAN_EVENT"]
    assert out.orphans[0].state == State.ORPHAN_EVENT


def test_campaign_context_lost():
    c = Campaign("google", "cpc", "brand")
    out = run([order(campaign=c)], analytics=[purchase(campaign=Campaign())], audit=[attempt()])
    assert only(out).state == State.MATCHED
    assert labels(out) == ["CAMPAIGN_CONTEXT_LOST"]


def test_campaign_comparison_is_case_insensitive():
    out = run([order(campaign=Campaign("Google", "CPC", "Brand"))],
              analytics=[purchase(campaign=Campaign("google", "cpc", "brand"))], audit=[attempt()])
    assert out.findings == []


def test_refunded_order_is_not_a_lost_purchase():
    out = run([order()], analytics=[purchase()], audit=[attempt()], refunds=[refund()])
    assert only(out).state == State.MATCHED
    assert labels(out) == ["REFUND_NOT_OBSERVED"]  # refund event missing, purchase is fine


def test_missing_expectation_defaults_eligible_and_flags():
    out = run([order()], expectations=[], analytics=[purchase()])
    assert only(out).consent_eligible is True
    assert labels(out) == ["EXPECTATION_MISSING"]


def test_tenant_isolation_rejects_foreign_records():
    with pytest.raises(TenantMismatchError):
        run([order()], analytics=[purchase(adv="lumen_beauty")])
    with pytest.raises(TenantMismatchError):
        run([order(adv="lumen_beauty")])


def test_as_of_must_be_aware():
    with pytest.raises(ValueError):
        run([order()], as_of=AS_OF.replace(tzinfo=None))


def test_summary_revenue_excludes_pending_and_consent():
    orders = [order("NWO-1"), order("NWO-2", hours_ago=5), order("NWO-3")]
    exps = [expectation("NWO-1"), expectation("NWO-2"), expectation("NWO-3", eligible=False)]
    out = run(orders, expectations=exps, analytics=[purchase("NWO-1")], audit=[attempt("NWO-1")])
    rev = out.summary["revenue"]
    assert rev["expected_value"] == "223.00" and rev["value_discrepancy"] == "0.00"
    assert out.summary["states"] == {"CONSENT_EXCLUDED": 1, "MATCHED": 1, "PENDING_EXPORT": 1}
