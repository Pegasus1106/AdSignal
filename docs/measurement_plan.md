# Measurement plan

Applies to all three fictional advertisers. Advertiser-specific differences (currency,
value definition, delivery window, event names) live in `config/advertisers/*.yaml`.

All customers and orders are synthetic. No names, emails, addresses, or payment data
are collected or sent to analytics.

## Principles

- **Transaction ID**: the ledger generates a globally unique, advertiser-prefixed ID
  (`NWO-`, `LMB-`, `KSB-` + 10 hex chars). The browser must send this exact ID.
- **Value definition**: per advertiser. `items_subtotal` = sum(price × quantity),
  excluding tax and shipping (Northwind, Lumen). `order_total` = subtotal + tax +
  shipping (Kestrel). Reconciliation uses the same definition on both sides.
- **Tax, shipping, refunds** are separate fields, never folded into `value` unless the
  value definition says so.
- **Currency** is always the order currency (ISO 4217). No conversion.
- **Consent**: basic consent mode. GTM does not load until analytics consent is granted.
  Orders placed without consent are recorded in the ledger with
  `consent_eligible = false` and are excluded from the reconciliation denominator.
- **Time**: UTC internally. Reporting timezone per advertiser config is for display.

## Events

| Event | User action | Required fields | Expected frequency | Validation rule |
| --- | --- | --- | --- | --- |
| `view_item` | Opens a product page | `items[1]`, `value`, `currency` | ≤1 per product page view | items non-empty; currency present when value set |
| `add_to_cart` | Clicks “Add to cart” | `items[1]`, `value`, `currency` | 1 per click | same as above |
| `begin_checkout` | Clicks “Checkout” in the cart | `items[]`, `value`, `currency` | 1 per checkout start | same as above |
| `purchase` | Lands on confirmation after the order API succeeds | `transaction_id`, `value`, `tax`, `shipping`, `currency`, `items[]` | **exactly 1 per transaction**, including across reloads | transaction ID equals ledger ID; currency equals order currency; value equals value definition; items match ledger lines |
| `refund` | Issues a refund on the confirmation page | `transaction_id` (original), `value` (refund amount), `currency`, `items[]` | 1 per refund | transaction ID refers to an existing order |

Item fields: `item_id` (product ID), `item_name`, `item_category`, `price`, `quantity`.

Custom parameters on every ecommerce push (registered as event-scoped custom
dimensions in GA4 if you want to see them in reports):

| Parameter | Source | Purpose |
| --- | --- | --- |
| `demo_session_id` | `sessionStorage` | Links orphan analytics events to ledger orders |
| `adsignal_campaign_source` / `adsignal_campaign_medium` / `adsignal_campaign_name` | landing UTM stored in `sessionStorage` | Shows campaign context preserved through checkout. Prefixed because GA4 reserves `campaign_source`/`campaign_medium`/`campaign_name` for attribution. |

## Duplicate protection

On the confirmation page, the purchase push is guarded by
`localStorage['adsignal:purchase_sent:<transaction_id>']`. A reload records an
event-audit row with `delivery_status = suppressed_duplicate` instead of pushing
again. This evidence lets the diagnostic engine identify a broken guard even when
GA4 deduplicates the repeat by transaction ID.

## Delivery windows

GA4 daily export can arrive a day or more after the events. A transaction is
`PENDING_EXPORT` until `created_at + delivery_window_hours`:

| Advertiser | Window |
| --- | --- |
| northwind_outdoor | 72 h |
| lumen_beauty | 96 h |
| kestrel_books | 72 h |

## Validation methods

1. **Contract check in the browser** (`frontend/src/measurement/contract.ts`), recorded in
   the event audit.
2. **GTM Preview** (Tag Assistant): confirm the GA4 event tag fires on the custom
   event and reads the Data Layer Variables listed in `docs/handoff/tag_mappings.md`.
3. **Network inspection**: the `collect` request to GA4 carries `ep.transaction_id`,
   `cu` (currency), and item parameters.
4. **GA4 DebugView**: purchase appears once with the expected parameters.
5. **BigQuery export**: rows reconcile against the ledger (`sql/bigquery/`).
6. **Playwright journeys** (`frontend/e2e/`): dataLayer + audit + ledger agree.
