# Troubleshooting case study (template + synthetic example)

> **Data source:** the example below uses the synthetic fixture dataset
> (`fixtures/fault_manifest.yaml`, seed 20261224). It demonstrates the workflow;
> it is not a real client incident. Replace it with a case built on your real GA4
> demo-property data once the export is running, and label which numbers came from where.

## Situation

Northwind Outdoor (fictional) reports that for the four weeks ending 2026-12-20,
their ledger shows more revenue than analytics.

## Before

From a validation run as of 2026-12-20 12:00 UTC (source: fixtures):

| Metric | Value |
| --- | --- |
| Ledger transactions | 334 |
| Consent-excluded (not expected in analytics) | 27 |
| Eligible, window closed | 297 |
| Pending export (window open) | 10 |
| Missing after window | 17 |
| Value discrepancy (closed windows) | −3,711.53 USD |

The naive comparison “334 orders vs N analytics purchases” would have counted the 27
consent-denied orders and 10 pending orders as losses. They are not.

## Evidence and diagnosis

| Rule | Count | Evidence | Cause |
| --- | --- | --- | --- |
| ADS-004 MISSING_PURCHASE_TAG | 10 | Ledger order, funnel events present, no emission attempt | Purchase trigger did not fire |
| ADS-003 TRANSACTION_ID_MISMATCH | 7 | Orphan purchase in the same session with the unprefixed order number | Tag reads display order number |
| ADS-007 VALUE_MISMATCH | 10 | `value` equals the order total / tax and shipping swapped | Wrong variable mapping |
| ADS-002 INVALID_REVENUE_EVENT | 7 | Audit `validation_errors: [missing_currency]` | Currency variable empty |
| ADS-001 DUPLICATE_EMISSION | 10 | Two `sent` attempts minutes apart | Reload guard missing |
| ADS-006 CAMPAIGN_CONTEXT_LOST | 10 | Ledger has UTM, event has none | UTM read from confirmation URL |

## Fix (proposed, reviewed by a person)

See the `suggested_fix` on each finding and `docs/handoff/tag_mappings.md`.

## After

Re-run with the corrected implementation and the delayed batch loaded
(`seed-fixtures --include-late`). Record the new state counts here.

| Metric | Before | After |
| --- | --- | --- |
| Missing after window | 17 | |
| Value discrepancy | −3,711.53 USD | |
| Open high-severity findings | 44 | |

## Limitations

- Fixture faults were designed alongside the detector, so perfect precision/recall on
  them shows the rules work as specified, not how they generalize to messy data.
- No currency conversion; each advertiser reconciles in its own currency.
