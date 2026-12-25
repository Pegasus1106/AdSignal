-- Transaction-level reconciliation in BigQuery (SELECT only; sandbox-safe).
-- Joins the batch-loaded ledger snapshot with normalized GA4 purchases on
-- (advertiser_id, transaction_id). This is a warehouse cross-check of the Python
-- engine; event-audit-based rules (duplicate emission, missing tag vs collection gap)
-- run in the Python engine, which has the first-party audit evidence.
--
-- Placeholders: {{PROJECT_ID}}, {{ADVERTISER_ID}}, {{AS_OF}} (e.g. 2026-12-20T12:00:00Z),
--               {{VALUE_DEFINITION}} ('items_subtotal' or 'order_total'), {{START}}/{{END}}.
DECLARE as_of TIMESTAMP DEFAULT TIMESTAMP('{{AS_OF}}');

WITH ledger AS (
  SELECT
    advertiser_id, transaction_id, TIMESTAMP(created_at) AS created_at, currency,
    CAST(subtotal AS NUMERIC) AS subtotal, CAST(tax AS NUMERIC) AS tax, CAST(shipping AS NUMERIC) AS shipping,
    consent_eligible, window_hours,
    IF('{{VALUE_DEFINITION}}' = 'order_total',
       CAST(subtotal AS NUMERIC) + CAST(tax AS NUMERIC) + CAST(shipping AS NUMERIC),
       CAST(subtotal AS NUMERIC)) AS expected_value
  FROM `{{PROJECT_ID}}.adsignal_ledger.orders_snapshot_{{ADVERTISER_ID}}`
  WHERE advertiser_id = '{{ADVERTISER_ID}}'
),
purchases AS (
  SELECT
    transaction_id,
    COUNT(*) AS purchase_rows,
    ARRAY_AGG(STRUCT(value, currency, event_time) ORDER BY event_time LIMIT 1)[OFFSET(0)] AS first_obs
  FROM `{{PROJECT_ID}}.adsignal_reconciliation.ga4_normalized_ecommerce_{{ADVERTISER_ID}}`
  WHERE event_name = 'purchase'
    AND export_date_suffix BETWEEN '{{START}}' AND '{{END}}'
    AND transaction_id IS NOT NULL
  GROUP BY transaction_id
),
joined AS (
  SELECT
    l.*, p.purchase_rows, p.first_obs.value AS observed_value, p.first_obs.currency AS observed_currency,
    TIMESTAMP_ADD(l.created_at, INTERVAL l.window_hours HOUR) AS window_closes_at
  FROM ledger l
  LEFT JOIN purchases p USING (transaction_id)
)
SELECT
  transaction_id,
  created_at,
  currency,
  expected_value,
  observed_value,
  observed_currency,
  purchase_rows,
  CASE
    WHEN consent_eligible IS FALSE THEN 'CONSENT_EXCLUDED'
    WHEN purchase_rows IS NULL AND as_of < window_closes_at THEN 'PENDING_EXPORT'
    WHEN purchase_rows IS NULL THEN 'MISSING_AFTER_WINDOW'
    WHEN observed_currency IS NULL OR observed_currency != currency THEN 'CURRENCY_MISMATCH'
    WHEN ABS(observed_value - expected_value) > 0.01 THEN 'VALUE_MISMATCH'
    WHEN purchase_rows > 1 THEN 'DUPLICATE_EMISSION'
    ELSE 'MATCHED'
  END AS state
FROM joined
UNION ALL
-- Orphan purchases: analytics transaction IDs with no ledger order.
SELECT
  p.transaction_id, CAST(NULL AS TIMESTAMP), CAST(NULL AS STRING), CAST(NULL AS NUMERIC),
  p.first_obs.value, p.first_obs.currency, p.purchase_rows, 'ORPHAN_EVENT'
FROM purchases p
LEFT JOIN ledger l USING (transaction_id)
WHERE l.transaction_id IS NULL
ORDER BY state, transaction_id;
