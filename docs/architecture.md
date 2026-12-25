# Architecture

```mermaid
flowchart TD
    A[Demo storefront<br/>React, consent banner, dataLayer] -->|POST /orders, /refunds| B[FastAPI order service]
    A -->|POST /event-audit| B
    B --> C[(Local PostgreSQL ledger)]
    A -->|only after consent| D[GTM → GA4 demo property]
    D -->|daily export| E[(BigQuery Sandbox)]
    C -->|export-ledger + bq load| E
    E -->|bq_extract_ga4.sh| F[Normalizer<br/>source = ga4_export]
    G[Fixture generator<br/>source = fixture] --> F
    F --> C
    C --> H[Reconciliation engine + diagnostic rules]
    H --> I[Agency dashboard, findings, runbook]
```

## Components

| Path | Responsibility |
| --- | --- |
| `config/advertisers/*.yaml` | Per-advertiser config, validated by `adsignal/config.py` |
| `backend/adsignal/api/` | HTTP API; tenant comes from the API key, never the request body |
| `backend/adsignal/db.py` | SQLAlchemy models (orders, order_items, refunds, measurement_expectations, event_audit, analytics_events, validation_runs, reconciliation_results, findings) |
| `backend/adsignal/reconciliation/` | Pure-Python engine and rule catalog (no DB dependency) |
| `backend/adsignal/normalize.py` | GA4 export rows → normalized events |
| `backend/adsignal/fixtures/` | Deterministic synthetic data + fault injection |
| `backend/adsignal/evaluation.py` | Precision/recall against fixture ground truth |
| `frontend/src/measurement/` | Consent, campaign context, event contract, emitter with reload guard |
| `frontend/src/dashboard/` | Agency dashboard |
| `sql/bigquery/` | Sandbox-safe SQL (SELECT, views) and ledger schema |

## Data separation

- Orders created through the app are `data_source = app` and reconcile only against
  `analytics_events.source = ga4_export`.
- Fixture orders are `data_source = fixture` and reconcile only against
  `source = fixture`.
- The fault manifest and `_ground_truth/` are read only by the generator and evaluator.

## Reconciliation states

Per transaction, in precedence order when several apply:

1. `CONSENT_EXCLUDED`: measurement plan excludes it (consent denied).
2. `PENDING_EXPORT`: no analytics row and the delivery window is still open.
3. `MISSING_AFTER_WINDOW`: eligible, window closed, no analytics row.
4. `CURRENCY_MISMATCH` → `VALUE_MISMATCH` → `DUPLICATE_EMISSION` → `MATCHED`.

Analytics purchases with no ledger order are `ORPHAN_EVENT`. If an orphan shares a
demo session with an unmatched order, the order gets a `TRANSACTION_ID_MISMATCH` finding.

Findings are separate from states: one transaction can be `MATCHED` and still have a
`CAMPAIGN_CONTEXT_LOST` finding.

## API

| Method | Path | Role |
| --- | --- | --- |
| GET | `/storefront/catalog` | storefront |
| POST | `/orders` | storefront |
| GET | `/orders/{transaction_id}` | storefront |
| POST | `/refunds` | storefront |
| POST | `/event-audit` | storefront |
| GET | `/advertisers`, `/rules` | agency |
| POST/GET | `/validation-runs` | agency |
| GET/PATCH | `/findings`, `/findings/{id}` | agency |
| GET | `/reports/funnel`, `/reports/reconciliation` | agency |
| GET | `/reports/daily` (bucketed in the advertiser's reporting timezone) | agency |
| GET | `/transactions/{transaction_id}` | agency |

Interactive docs: http://127.0.0.1:8000/docs while the API is running.
