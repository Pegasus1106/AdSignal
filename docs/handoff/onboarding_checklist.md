# Advertiser onboarding checklist

Time each run of this checklist (start → first validation run) and record it in the
table at the bottom. Only report onboarding time you actually measured.

## A. Configuration (no code changes)

- [ ] Copy an existing file in `config/advertisers/` to `<advertiser_id>.yaml`.
- [ ] Set `advertiser_id` (must equal the file name), `name` (mark “fictional”),
      `currency`, a unique `transaction_prefix`, `reporting_timezone`.
- [ ] Set `pricing` (tax rate, flat shipping, free-shipping threshold).
- [ ] Choose `measurement.value_definition` with the client: `items_subtotal` or `order_total`.
- [ ] Set `delivery_window_hours` from the client's observed export latency.
- [ ] List `compare_fields` (omit `tax` for zero-rated catalogs).
- [ ] Add the catalog; every `product_id` starts with `<prefix>-`.
- [ ] Bump `config_version` on every later change.
- [ ] `cd backend && .venv/bin/python -m adsignal.cli validate-config`
- [ ] Re-run `python scripts/generate_dev_keys.py` to issue a storefront key.

## B. Tagging

- [ ] Dedicated GA4 property and web data stream for the advertiser (demo only).
- [ ] GTM container configured per `docs/handoff/tag_mappings.md`.
- [ ] `VITE_GTM_ID` set in `frontend/.env.local`.
- [ ] GTM Preview: purchase fires once; reload shows `suppressed_duplicate` in the debug panel.
- [ ] GA4 DebugView: purchase parameters match the measurement plan.
- [ ] Denied path: no GA4 requests in the network tab.

## C. Data

- [ ] GA4 → BigQuery link (daily export) to the sandbox project.
- [ ] Place a handful of test orders; record transaction IDs.
- [ ] After export arrives: `scripts/bq_extract_ga4.sh`, then run validation with source
      **GA4 export**.
- [ ] Confirm test orders are `MATCHED` (or explain each finding).

## D. Tests

- [ ] Add the advertiser to `ADVERTISERS` in `frontend/e2e/journeys.spec.ts` and the e2e
      key file, then `npm run e2e`.
- [ ] `cd backend && .venv/bin/pytest`.

## Onboarding log

| Date | Advertiser | Sections completed | Minutes | Notes |
| --- | --- | --- | --- | --- |
| | | | | |
