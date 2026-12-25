"""Small builders for hand-written engine scenarios."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

from adsignal.config import advertisers
from adsignal.reconciliation import reconcile
from adsignal.reconciliation.types import (
    AnalyticsEvent,
    AuditRecord,
    Campaign,
    Expectation,
    Item,
    LedgerOrder,
    LedgerRefund,
)

AS_OF = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
ADV = "northwind_outdoor"
CFG = advertisers()[ADV]

# Two tents (189.00 x1) + headlamp (34.00 x1): subtotal 223.00, tax 17.84, free shipping.
ITEMS = (Item("NWO-TENT-2P", 1, D("189.00")), Item("NWO-LAMP-HD", 1, D("34.00")))


def order(txn="NWO-AAA", *, hours_ago=200, session="s-1", campaign=Campaign(), adv=ADV, currency="USD",
          subtotal="223.00", tax="17.84", shipping="0.00", items=ITEMS) -> LedgerOrder:
    return LedgerOrder(adv, txn, AS_OF - timedelta(hours=hours_ago), D(subtotal), D(tax), D(shipping), currency,
                       "confirmed", items, session, campaign)


def expectation(txn="NWO-AAA", eligible=True, adv=ADV) -> Expectation:
    return Expectation(adv, txn, eligible, "purchase", None)


def purchase(txn="NWO-AAA", *, eid="e1", hours_ago=199.9, session="s-1", value="223.00", tax="17.84",
             shipping="0.00", currency="USD", items=ITEMS, campaign=Campaign(), adv=ADV) -> AnalyticsEvent:
    return AnalyticsEvent(eid, adv, "purchase", AS_OF - timedelta(hours=hours_ago), "fixture", txn,
                          None if value is None else D(value), None if tax is None else D(tax),
                          None if shipping is None else D(shipping), currency, items, session, campaign)


def attempt(txn="NWO-AAA", *, aid="a1", n=1, status="sent", errors=(), hours_ago=199.9) -> AuditRecord:
    return AuditRecord(aid, ADV, "purchase", AS_OF - timedelta(hours=hours_ago), n, status,
                       "invalid" if errors else "valid", txn, "s-1", tuple(errors))


def refund(txn="NWO-AAA", hours_ago=150) -> LedgerRefund:
    return LedgerRefund(ADV, "RF-1", txn, D("34.00"), AS_OF - timedelta(hours=hours_ago),
                        (Item("NWO-LAMP-HD", 1, D("34.00")),))


def run(orders, expectations=None, analytics=(), audit=(), refunds=(), cfg=CFG, as_of=AS_OF):
    if expectations is None:
        expectations = [expectation(o.transaction_id, adv=o.advertiser_id) for o in orders]
    return reconcile(cfg, orders=orders, expectations=expectations, analytics=list(analytics),
                     audit=list(audit), refunds=list(refunds), as_of=as_of)


def only(out):
    assert len(out.transactions) == 1
    return out.transactions[0]
