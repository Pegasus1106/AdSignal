#!/usr/bin/env bash
# Batch-load a ledger snapshot into BigQuery (load job, not streaming; sandbox-compatible).
#
# Required environment:
#   GCP_PROJECT_ID   sandbox project with NO billing account linked
#   ADVERTISER_ID    e.g. northwind_outdoor
# Optional:
#   BQ_LOCATION      default US (keep all project resources in one location)
#
# Requires the Google Cloud CLI (`bq`) authenticated with `gcloud auth login`.
set -euo pipefail

: "${GCP_PROJECT_ID:?set GCP_PROJECT_ID}"
: "${ADVERTISER_ID:?set ADVERTISER_ID}"
LOCATION="${BQ_LOCATION:-US}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SNAPSHOT="$ROOT/reports/generated/ledger_${ADVERTISER_ID}.jsonl"

echo "Checking that project ${GCP_PROJECT_ID} has no billing account linked..."
if command -v gcloud >/dev/null; then
  billing=$(gcloud billing projects describe "$GCP_PROJECT_ID" --format='value(billingEnabled)' 2>/dev/null || echo "unknown")
  if [[ "$billing" == "True" ]]; then
    echo "Billing is enabled on ${GCP_PROJECT_ID}. This project plan expects an unbilled sandbox project." >&2
    echo "Set ALLOW_BILLED_PROJECT=1 to continue anyway." >&2
    [[ "${ALLOW_BILLED_PROJECT:-0}" == "1" ]] || exit 1
  fi
fi

(cd "$ROOT/backend" && .venv/bin/python -m adsignal.cli export-ledger --advertiser "$ADVERTISER_ID" --out "$SNAPSHOT")

bq show --dataset "${GCP_PROJECT_ID}:adsignal_ledger" >/dev/null 2>&1 || \
  bq --location="$LOCATION" mk --dataset "${GCP_PROJECT_ID}:adsignal_ledger"

# Sandbox has no DML, so each advertiser gets its own snapshot table, replaced wholesale by the load job.
bq --location="$LOCATION" load \
  --source_format=NEWLINE_DELIMITED_JSON \
  --replace \
  --max_bad_records=0 \
  "${GCP_PROJECT_ID}:adsignal_ledger.orders_snapshot_${ADVERTISER_ID}" \
  "$SNAPSHOT" \
  "$ROOT/sql/bigquery/ledger_snapshot_schema.json"

echo "Loaded ${SNAPSHOT} into ${GCP_PROJECT_ID}.adsignal_ledger.orders_snapshot_${ADVERTISER_ID}"
echo "Note: sandbox tables expire automatically after 60 days. Keep the local snapshot."
