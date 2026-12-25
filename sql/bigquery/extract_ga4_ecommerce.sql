-- Extract raw GA4 ecommerce rows from the daily export for normalization by
-- `python -m adsignal.cli load-ga4`. SELECT only: compatible with BigQuery Sandbox
-- (no DML, no streaming).
--
-- Placeholders (filled by scripts/bq_extract_ga4.sh):
--   {{PROJECT_ID}}    Google Cloud project that holds the GA4 export (sandbox, no billing)
--   {{GA4_DATASET}}   analytics_<property_id>
--   {{START}} {{END}} YYYYMMDD date suffixes. Always keep this filter; it bounds bytes scanned.
--
-- Note: `session_traffic_source_last_click` exists only in newer exports. If your
-- export lacks it, run the script with OMIT_SESSION_SOURCE=1.
SELECT
  event_date,
  event_timestamp,
  event_name,
  user_pseudo_id,
  event_bundle_sequence_id,
  event_params,
  ecommerce,
  collected_traffic_source,
  items{{SESSION_SOURCE_COLUMN}}
FROM `{{PROJECT_ID}}.{{GA4_DATASET}}.events_*`
WHERE _TABLE_SUFFIX BETWEEN '{{START}}' AND '{{END}}'
  AND event_name IN ('view_item', 'add_to_cart', 'begin_checkout', 'purchase', 'refund')
ORDER BY event_timestamp
