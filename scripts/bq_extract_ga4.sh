#!/usr/bin/env bash
# Extract GA4 export ecommerce rows and load them locally as source=ga4_export.
#
# Required environment:
#   GCP_PROJECT_ID   project holding the GA4 BigQuery export (sandbox, no billing)
#   GA4_PROPERTY_ID  numeric GA4 property ID of the dedicated demo property
#   ADVERTISER_ID    which advertiser config this property belongs to
#   START END        YYYYMMDD date range (always bounded to limit bytes scanned)
# Optional:
#   MAX_BYTES        maximum bytes billed guard, default 1 GB
#   OMIT_SESSION_SOURCE=1  if your export has no session_traffic_source_last_click column
set -euo pipefail

: "${GCP_PROJECT_ID:?set GCP_PROJECT_ID}"
: "${GA4_PROPERTY_ID:?set GA4_PROPERTY_ID}"
: "${ADVERTISER_ID:?set ADVERTISER_ID}"
: "${START:?set START (YYYYMMDD)}"
: "${END:?set END (YYYYMMDD)}"
MAX_BYTES="${MAX_BYTES:-1000000000}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/reports/generated/ga4_${ADVERTISER_ID}_${START}_${END}.json"
mkdir -p "$ROOT/reports/generated"

SESSION_COL=",
  session_traffic_source_last_click"
[[ "${OMIT_SESSION_SOURCE:-0}" == "1" ]] && SESSION_COL=""

SQL=$(sed \
  -e "s/{{PROJECT_ID}}/${GCP_PROJECT_ID}/g" \
  -e "s/{{GA4_DATASET}}/analytics_${GA4_PROPERTY_ID}/g" \
  -e "s/{{START}}/${START}/g" \
  -e "s/{{END}}/${END}/g" \
  "$ROOT/sql/bigquery/extract_ga4_ecommerce.sql")
SQL="${SQL//\{\{SESSION_SOURCE_COLUMN\}\}/$SESSION_COL}"

echo "Dry run (bytes that would be processed):"
bq query --use_legacy_sql=false --dry_run "$SQL"

bq query --use_legacy_sql=false --format=json --max_rows=100000 \
  --maximum_bytes_billed="$MAX_BYTES" "$SQL" > "$OUT"

(cd "$ROOT/backend" && .venv/bin/python -m adsignal.cli load-ga4 \
  --advertiser "$ADVERTISER_ID" --file "$OUT" --batch-id "ga4_${START}_${END}")
