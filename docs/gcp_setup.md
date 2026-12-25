# Google setup: GA4, GTM, BigQuery Sandbox

Everything else in AdSignal runs locally without Google accounts. This part connects
a **dedicated demo** GA4 property so you can record a small, separate set of real
events. Target cost: $0 (no billing account on the BigQuery project).

## What you will need to provide

| Item | Where it comes from | Where it goes |
| --- | --- | --- |
| GTM web container ID (`GTM-XXXXXXX`) | tagmanager.google.com | `frontend/.env.local` → `VITE_GTM_ID` |
| GA4 measurement ID (`G-XXXXXXXXXX`) | GA4 Admin → Data streams | GTM Google tag (not stored in this repo) |
| GA4 property ID (numeric) | GA4 Admin → Property details | `GA4_PROPERTY_ID` env var for `scripts/bq_extract_ga4.sh` |
| Google Cloud project ID | console.cloud.google.com | `GCP_PROJECT_ID` env var |
| `gcloud` / `bq` login | `gcloud auth login` on your machine | local credential store (never committed) |

No service-account key files are needed. Use your own user login with `gcloud auth login`
and keep credentials out of the repository.

## Steps

1. **Cloud project (sandbox)**: create a new project for AdSignal. Do not link a billing
   account. Open BigQuery; it should show the sandbox banner.
2. **GA4 property**: create a property named e.g. “AdSignal demo – northwind_outdoor
   (synthetic)”, currency USD, plus a web data stream for `http://127.0.0.1:5173`.
3. **BigQuery link**: GA4 Admin → Product links → BigQuery links → choose the sandbox
   project, **Daily** export. Streaming export is not available in the sandbox.
   The first export can take a day or more.
4. **GTM container**: create a Web container and configure it per
   `docs/handoff/tag_mappings.md`. Publish a version (or use Preview only).
5. Put the container ID in `frontend/.env.local` (`VITE_GTM_ID=GTM-XXXXXXX`) and restart
   `npm run dev`.
6. **Validate**: GTM Preview → place an order with consent granted → GA4 DebugView.
   Record the transaction IDs you used.
7. **After the export arrives**:

   ```bash
   export GCP_PROJECT_ID=your-sandbox-project GA4_PROPERTY_ID=123456789 \
          ADVERTISER_ID=northwind_outdoor START=20261201 END=20261231
   ./scripts/bq_extract_ga4.sh        # dry run, bounded query, then local load
   ./scripts/bq_load_ledger.sh        # optional: ledger snapshot to BigQuery for SQL cross-checks
   ```

   Then run validation in the dashboard with source **GA4 export**.

## Sandbox constraints to keep in mind

- Tables expire after 60 days. Keep local copies of extracts (`reports/generated/`).
- No DML and no streaming. AdSignal uses load jobs, views, and SELECT queries only.
- Storage and query limits apply. The extract script runs a dry run first and sets
  `--maximum_bytes_billed`. BigQuery counts at least 10 MiB per query, so a cap below
  10485760 bytes makes every query fail.
- If a limit blocks work, keep the project unbilled and use the local fixture mode
  rather than upgrading for a demo.

## What to claim

Report real GA4 results only for the transactions you verified in DebugView and in
the export. Fixture results are simulation and must be labeled as such.
