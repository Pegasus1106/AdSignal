# Incident runbook: “orders and analytics disagree”

Use this when a client says their order count or revenue does not match analytics.

## 1. Frame the question

- Which advertiser, which date range, which timezone? (AdSignal computes in UTC.)
- Which number disagrees: transactions, value, product revenue, or refunds?
- Is the client comparing against the GA4 UI (which may show modeled or thresholded
  data) or the BigQuery export? AdSignal reconciles at the transaction level against
  the export; do not promise that UI totals will equal raw export totals.

## 2. Make sure the inputs are complete

1. Load the latest GA4 export batch: `scripts/bq_extract_ga4.sh`.
2. Confirm the analytics source in the dashboard is **GA4 export**, not fixtures.
3. Run validation with `as_of` = now.
4. Check `PENDING_EXPORT`. Pending transactions are not losses; wait for the window.

## 3. Work the findings by severity

| Rule | First check | Typical fix |
| --- | --- | --- |
| ADS-010 CONSENT_VIOLATION (critical) | Was GTM loaded before consent? | Gate container load on consent; re-test the denied path |
| ADS-001 DUPLICATE_EMISSION | Event audit shows two `sent` attempts? | Restore per-transaction guard; switch purchase trigger to custom event |
| ADS-002 INVALID_REVENUE_EVENT | `validation_errors` in event audit | Populate currency from the order response |
| ADS-003 TRANSACTION_ID_MISMATCH | Orphan event in the same session | Map transaction_id to the ledger ID |
| ADS-004 MISSING_PURCHASE_TAG | No audit attempt at all | GTM Preview on the confirmation flow; fix trigger |
| ADS-005 COLLECTION_GAP | Attempt `sent` but no export row | Network tab, DebugView, measurement ID, data filters |
| ADS-007 VALUE_MISMATCH | Compare `differing_fields` | Remap value/tax/shipping per the measurement plan |
| ADS-006 CAMPAIGN_CONTEXT_LOST | Ledger UTM vs event campaign params | Read stored landing context, not the confirmation URL |
| ADS-009 ORPHAN_EVENT | Is it test traffic from another environment? | Isolate environments; check ID mapping |

For each finding, open the transaction view to see the ledger order, expectation,
every emission attempt, and every analytics row for the same transaction or session.

## 4. Fix and verify

1. Write the proposed GTM/site change in the finding's resolution note.
   AdSignal never publishes tag changes; a person reviews and publishes them.
2. Mark the finding **acknowledged**.
3. After publishing, run the matching Playwright journey and a manual DebugView check.
4. Wait for the next export, re-run validation, and mark the finding **resolved** when it
   no longer appears.

## 5. Report back

Use `docs/handoff/case_study.md` as the template: what disagreed, the evidence, the
cause, the fix, and the before/after numbers, with sample sizes and which numbers
came from real GA4 data versus fixtures.
