-- Warehouse-side normalization of GA4 ecommerce events (a VIEW: no DML, sandbox-safe).
-- One view per advertiser, because each advertiser has its own dedicated GA4 property.
-- Mirrors backend/adsignal/normalize.py so the Python runner and BigQuery agree.
-- Money is rounded to NUMERIC(2dp) to avoid float comparisons.
CREATE OR REPLACE VIEW `{{PROJECT_ID}}.adsignal_reconciliation.ga4_normalized_ecommerce_{{ADVERTISER_ID}}` AS
WITH base AS (
  SELECT
    e.*,
    (SELECT value.string_value FROM UNNEST(event_params) WHERE key = 'transaction_id') AS p_transaction_id,
    (SELECT COALESCE(value.double_value, value.float_value, CAST(value.int_value AS FLOAT64))
       FROM UNNEST(event_params) WHERE key = 'value') AS p_value,
    (SELECT COALESCE(value.double_value, value.float_value, CAST(value.int_value AS FLOAT64))
       FROM UNNEST(event_params) WHERE key = 'tax') AS p_tax,
    (SELECT COALESCE(value.double_value, value.float_value, CAST(value.int_value AS FLOAT64))
       FROM UNNEST(event_params) WHERE key = 'shipping') AS p_shipping,
    (SELECT value.string_value FROM UNNEST(event_params) WHERE key = 'currency') AS p_currency,
    (SELECT value.string_value FROM UNNEST(event_params) WHERE key = 'demo_session_id') AS p_session,
    (SELECT value.string_value FROM UNNEST(event_params) WHERE key = 'adsignal_campaign_source') AS p_source,
    (SELECT value.string_value FROM UNNEST(event_params) WHERE key = 'adsignal_campaign_medium') AS p_medium,
    (SELECT value.string_value FROM UNNEST(event_params) WHERE key = 'adsignal_campaign_name') AS p_campaign
  FROM `{{PROJECT_ID}}.{{GA4_DATASET}}.events_*` AS e
  WHERE event_name IN ('view_item', 'add_to_cart', 'begin_checkout', 'purchase', 'refund')
)
SELECT
  '{{ADVERTISER_ID}}' AS advertiser_id,
  'ga4_export' AS source,
  _TABLE_SUFFIX AS export_date_suffix,
  CONCAT('ga4:', user_pseudo_id, ':', CAST(event_timestamp AS STRING), ':', event_name, ':',
         CAST(event_bundle_sequence_id AS STRING)) AS event_id,
  event_name,
  TIMESTAMP_MICROS(event_timestamp) AS event_time,
  COALESCE(p_transaction_id, NULLIF(ecommerce.transaction_id, '(not set)')) AS transaction_id,
  ROUND(CAST(p_value AS NUMERIC), 2) AS value,
  ROUND(CAST(COALESCE(p_tax, ecommerce.tax_value) AS NUMERIC), 2) AS tax,
  ROUND(CAST(COALESCE(p_shipping, ecommerce.shipping_value) AS NUMERIC), 2) AS shipping,
  p_currency AS currency,
  p_session AS session_id,
  -- Site-preserved context first, then GA4's event-level collected campaign.
  IF(p_source IS NOT NULL OR p_campaign IS NOT NULL, p_source, collected_traffic_source.manual_source) AS campaign_source,
  IF(p_source IS NOT NULL OR p_campaign IS NOT NULL, p_medium, collected_traffic_source.manual_medium) AS campaign_medium,
  IF(p_source IS NOT NULL OR p_campaign IS NOT NULL, p_campaign, collected_traffic_source.manual_campaign_name) AS campaign_name,
  ARRAY(SELECT AS STRUCT item_id AS product_id, quantity, ROUND(CAST(price AS NUMERIC), 2) AS unit_price
        FROM UNNEST(items)) AS items
FROM base;
