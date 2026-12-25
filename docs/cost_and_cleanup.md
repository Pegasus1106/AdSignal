# Cost controls and cleanup

## Default setup: no cloud bill

| Component | Where it runs | Cost |
| --- | --- | --- |
| React storefront + dashboard | local Vite | none |
| FastAPI | local uvicorn | none |
| PostgreSQL | local Docker container (or SQLite) | none |
| Playwright, pytest | local | none |
| GA4, GTM | standard (free) editions | none |
| BigQuery | Sandbox project, **no billing account** | none |
| Google Ads API (optional, not built yet) | test accounts only | none |

Before connecting anything, check in the Cloud console that the BigQuery project
shows **no billing account**. `scripts/bq_load_ledger.sh` refuses to run against a
project with billing enabled unless you set `ALLOW_BILLED_PROJECT=1`.

## If you later host a read-only demo

Follow the limits in the project plan: Cloud Run with request-based billing,
min instances 0, max instances 1, one region, small logs, an alerts-only budget,
and no Cloud SQL/GKE/load balancers. Budget alerts are notifications, not a cap.
None of this is set up in the repository.

## Cleanup

Local:

```bash
docker compose down -v              # removes the local Postgres volume
rm -rf fixtures/generated reports/generated
rm -f config/api_keys.local.yaml frontend/.env.local
```

Google (do these by hand in the consoles):

1. GA4 Admin → BigQuery links → delete the link.
2. BigQuery → delete datasets `analytics_<property_id>`, `adsignal_ledger`,
   `adsignal_reconciliation`, or delete the whole sandbox project.
3. GA4 → move the demo property to trash.
4. GTM → delete the demo container.
5. `gcloud auth revoke` if you no longer need CLI access on this machine.

Export the repository, fixtures, SQL, screenshots, and demo recording before deleting.
