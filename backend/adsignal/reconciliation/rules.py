"""Catalog of deterministic diagnostic rules.

Each rule has a stable ID so findings, runbooks, and evaluation results can
refer to it. Fix text is a recommendation for a human to review; AdSignal never
publishes tag changes itself.
"""

from __future__ import annotations

from dataclasses import dataclass

from .types import Severity


@dataclass(frozen=True)
class Rule:
    rule_id: str
    label: str
    severity: Severity
    title: str
    default_fix: str


RULES: dict[str, Rule] = {
    r.label: r
    for r in [
        Rule(
            "ADS-001",
            "DUPLICATE_EMISSION",
            Severity.HIGH,
            "Purchase emitted more than once for one transaction",
            "Guard the purchase push with a per-transaction flag (e.g. localStorage key "
            "'adsignal:purchase_sent:<transaction_id>') checked before pushing to the dataLayer, "
            "and fire the GTM purchase tag on the custom 'purchase' event rather than a Page View "
            "trigger on the confirmation URL.",
        ),
        Rule(
            "ADS-002",
            "INVALID_REVENUE_EVENT",
            Severity.HIGH,
            "Revenue event failed the event contract before delivery",
            "Populate ecommerce.currency from the order response (ISO 4217) in the dataLayer push "
            "and map it in the GA4 purchase tag. GA4 requires currency whenever value is set.",
        ),
        Rule(
            "ADS-003",
            "TRANSACTION_ID_MISMATCH",
            Severity.HIGH,
            "Analytics transaction ID does not match the ledger",
            "Read transaction_id from the order API response (advertiser-prefixed ledger ID) "
            "instead of the display order number; update the Data Layer Variable used by the "
            "purchase tag.",
        ),
        Rule(
            "ADS-004",
            "MISSING_PURCHASE_TAG",
            Severity.HIGH,
            "Eligible purchase never fired after the delivery window",
            "Check the purchase trigger in GTM Preview on the confirmation flow; confirm the "
            "trigger listens for the 'purchase' custom event and is not restricted to a URL "
            "pattern the checkout no longer uses.",
        ),
        Rule(
            "ADS-005",
            "COLLECTION_GAP",
            Severity.MEDIUM,
            "Purchase was sent by the browser but never appeared in the export",
            "Compare the network request in the browser with GA4 DebugView. Check for blocked "
            "requests, a wrong measurement ID in the tag, or data filters on the property.",
        ),
        Rule(
            "ADS-006",
            "CAMPAIGN_CONTEXT_LOST",
            Severity.MEDIUM,
            "Campaign context captured at landing was not sent with the purchase",
            "Persist UTM parameters at landing (sessionStorage 'adsignal:campaign_context') and "
            "read campaign_context from that stored context in the purchase push (sent as "
            "adsignal_campaign_source/medium/name), not from the confirmation page URL.",
        ),
        Rule(
            "ADS-007",
            "VALUE_MISMATCH",
            Severity.HIGH,
            "Purchase amounts differ from the ledger",
            "Map value, tax, and shipping to the separate order-response fields defined in the "
            "measurement plan, and confirm the value definition for this advertiser.",
        ),
        Rule(
            "ADS-008",
            "CURRENCY_MISMATCH",
            Severity.HIGH,
            "Purchase currency differs from the ledger currency",
            "Set ecommerce.currency from the order's currency, not a site-wide default.",
        ),
        Rule(
            "ADS-009",
            "ORPHAN_EVENT",
            Severity.MEDIUM,
            "Analytics purchase refers to no known order",
            "Confirm test traffic is isolated to the demo property and that the tag reads the "
            "ledger transaction ID. Investigate the session for a corresponding order.",
        ),
        Rule(
            "ADS-010",
            "CONSENT_VIOLATION",
            Severity.CRITICAL,
            "Analytics collected for a transaction where consent was denied",
            "Block GTM/GA4 loading until analytics_storage is granted; verify the consent "
            "default is set before any tag fires.",
        ),
        Rule(
            "ADS-011",
            "REFUND_NOT_OBSERVED",
            Severity.LOW,
            "Ledger refund has no matching analytics refund event",
            "Send a GA4 refund event with the original transaction_id when a refund is issued.",
        ),
        Rule(
            "ADS-012",
            "EXPECTATION_MISSING",
            Severity.LOW,
            "Order has no measurement expectation record",
            "Create the measurement_expectations row when the order is written so eligibility "
            "is explicit; the engine assumed the order was eligible.",
        ),
    ]
}

RULES_BY_ID = {r.rule_id: r for r in RULES.values()}
