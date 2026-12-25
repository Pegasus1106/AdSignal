# GA4 verification log (real platform checks)

Real events sent to the dedicated demo property. Orders are synthetic test orders
placed through the local storefront. Keep this separate from fixture results.

- GA4 property: 390181759 (measurement ID G-RXL3FXSNCL), BigQuery daily export to `adsignal-518804`
- GTM container: GTM-5462QC3W

## Checks

| Date (UTC) | Transaction ID | Method | Result | Notes |
| --- | --- | --- | --- | --- |
| 2026-12-25 | NWO-002013F075 | Headless Chromium, network capture | No GA4 hits | Container v1 published with no tags; workspace changes only fire in Preview |
| 2026-12-25 | NWO-FDC3A267A4 | Headless Chromium, network capture (container v2) | view_item, add_to_cart, begin_checkout, purchase each sent once to G-RXL3FXSNCL; reload sent no second purchase | `gcs=G101` (analytics granted, ads denied). Campaign custom params missing: see below |
| 2026-12-25 | NWO-B8A4E8A4AA | Same, raw purchase hit | `ep.transaction_id`, `cu=USD`, `epn.value=34`, `epn.tax=2.72`, `epn.shipping=6.95`, `pr1` item, `ep.demo_session_id` present | Campaign arrived as `cs/cm/cn`, not as custom params |
| 2026-12-25 | NWO-73E8448522 | Headless Chromium, network capture (container v3) + ledger API | Each funnel event sent once; reload suppressed (audit: attempt 1 `sent`, attempt 2 `suppressed_duplicate`). Purchase value 129, tax 10.32, shipping 6.95, USD, item and session ID equal the ledger. `ep.adsignal_campaign_source/medium/name` = google / cpc / adsignal_live_check_v3, equal to the ledger campaign | Campaign fix confirmed |
| 2026-12-25 | NWO-C70204BE23 | Manual order in Chrome (container v3), UTM google / cpc / ga4_test | Order confirmed: subtotal 189.00, tax 15.12, shipping 0.00, USD | Placed by hand; check its export row and DebugView |

## Defect found: reserved campaign parameter names

Event parameters named `campaign_source`, `campaign_medium`, and `campaign_name` were
converted by the Google tag into its own attribution fields (`cs`, `cm`, `cn`) instead of
being sent as custom parameters. That would override GA4's session attribution and leave
the BigQuery export without the custom fields AdSignal compares against the ledger.

Fix: renamed to `adsignal_campaign_source/medium/name` in the GTM container
(`scripts/build_gtm_container.py`), the normalizer, the BigQuery view, and the docs.
Applied in container v3 (published 2026-12-25).

## Pending

- [x] Re-test after container v3 is published: custom campaign params present as `ep.adsignal_campaign_*` (NWO-73E8448522).
- [ ] DebugView screenshot of one purchase.
- [ ] Export rows for the transactions above appear in `analytics_390181759.events_*`. BigQuery link confirmed 2026-12-25 05:29 UTC (GA4 export service account has `roles/bigquery.user` on the project); dataset not created yet.
- [ ] Reconcile those transactions with source `ga4_export`.
