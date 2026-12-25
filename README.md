# AdSignal

**Conversion measurement and troubleshooting for agency teams.** AdSignal reconciles an
advertiser's first-party order ledger with GA4 at the transaction level, explains every
discrepancy with evidence, and recommends a specific tagging fix.

It answers the question agency engineers get every week:
*"Why don't our orders match the conversions in analytics, what caused the difference,
and how do we fix it?"*

> **Portfolio project.** The three advertisers, their customers, and their orders are
> fictional and synthetic. Results from simulated data and from the real GA4 integration
> are reported separately below.

![Advertiser view: KPIs, value per day, revenue reconciliation, reconciliation states, funnel, and top issues](docs/images/dashboard-advertiser.png)

## Contents

- [Highlights](#highlights)
- [How it works](#how-it-works)
- [Results](#results)
- [Screenshots](#screenshots)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Testing](#testing)
- [Repository layout](#repository-layout)
- [Design decisions](#design-decisions)
- [Limitations and roadmap](#limitations-and-roadmap)
- [Documentation](#documentation)

## Highlights

- **Transaction-level reconciliation.** Each order is joined to analytics on
  `(advertiser_id, transaction_id)`. Instead of a single "missing" bucket, it gets an
  explicit state: `MATCHED`, `PENDING_EXPORT`, `CONSENT_EXCLUDED`, `MISSING_AFTER_WINDOW`,
  `VALUE_MISMATCH`, `CURRENCY_MISMATCH`, `ORPHAN_EVENT`, or `DUPLICATE_EMISSION`.
- **Twelve deterministic diagnostic rules** (`ADS-001` to `ADS-012`). Each finding carries
  evidence, expected and observed values, a root-cause hypothesis, and a suggested fix for
  human review. AdSignal never changes tags itself.
- **An independent event audit.** The storefront records every purchase emission attempt
  in the first-party backend, including suppressed reloads and failed contract checks.
  This lets AdSignal detect a broken duplicate guard even when GA4 deduplicates the repeat.
- **Consent-aware measurement.** GTM loads only after the visitor grants analytics consent
  (basic consent mode). Orders without consent are kept out of the denominator, so they
  are never reported as lost conversions.
- **Configuration instead of code forks.** Each advertiser is a validated YAML file that
  sets currency, value definition, delivery window, and event names. A test onboards a
  fourth advertiser from a new file alone.
- **Measurable detector quality.** A deterministic 1,000-transaction dataset contains eight
  injected fault classes. The ground truth is stored apart from the detector's inputs and
  scored for precision and recall.
- **Verified against a real GA4 property.** Live testing found and fixed a real tagging
  defect; see [Results](#results).

## How it works

```mermaid
flowchart LR
    A[Demo storefront<br/>React + consent banner] -->|orders, refunds,<br/>emission audit| B[FastAPI]
    B --> C[(PostgreSQL ledger)]
    A -->|after consent only| D[GTM → GA4]
    D -->|daily export| E[(BigQuery Sandbox)]
    E -->|bounded extract| F[Normalizer]
    G[Fault-injected<br/>fixture generator] --> F
    F --> C
    C --> H[Reconciliation engine<br/>+ diagnostic rules]
    H --> I[Agency dashboard]
```

1. **Collect.** The storefront writes orders to the ledger. The server prices every order,
   so the browser never sends a price. The storefront also pushes GA4 ecommerce events
   (`view_item`, `add_to_cart`, `begin_checkout`, `purchase`, `refund`) to the dataLayer,
   and it logs each emission attempt to the audit table.
2. **Ingest.** GA4's daily BigQuery export is pulled with a bounded, dry-run-checked query.
   The rows are normalized and labeled `source = ga4_export`. Synthetic data is always
   labeled `source = fixture`, and the two sources are never mixed in one run.
3. **Reconcile.** A pure-Python engine compares ledger, audit, and analytics records for
   each transaction. It applies each advertiser's value definition, currency, and delivery
   window, all in UTC.
4. **Diagnose.** The rules turn the evidence into findings. Examples include a purchase
   that was emitted twice, a currency missing from the payload, an orphan event linked to
   its order through a shared session, and UTM context dropped between landing and purchase.
5. **Review.** The dashboard shows the funnel, eligible versus observed transactions, the
   revenue gap per day, and the findings by severity. Each finding links to a timeline of
   the underlying records.

| Rule | Detects |
| --- | --- |
| ADS-001 `DUPLICATE_EMISSION` | Purchase sent more than once for one transaction |
| ADS-002 `INVALID_REVENUE_EVENT` | Event contract violation before delivery (for example, missing currency) |
| ADS-003 `TRANSACTION_ID_MISMATCH` | Analytics ID differs from the ledger; orphan linked by session |
| ADS-004 `MISSING_PURCHASE_TAG` | Checkout completed, no emission attempted, window closed |
| ADS-005 `COLLECTION_GAP` | Browser sent the event, but it never reached the export |
| ADS-006 `CAMPAIGN_CONTEXT_LOST` | Landing UTM recorded in the ledger but missing from the purchase |
| ADS-007 `VALUE_MISMATCH` | Value, tax, shipping, or line items differ; reports which fields |
| ADS-008 `CURRENCY_MISMATCH` | Wrong currency on the event |
| ADS-009 `ORPHAN_EVENT` | Analytics purchase with no ledger order |
| ADS-010 `CONSENT_VIOLATION` | Analytics collected although consent was denied |
| ADS-011 `REFUND_NOT_OBSERVED` | Ledger refund without a GA4 refund event |
| ADS-012 `EXPECTATION_MISSING` | Order written without a consent-eligibility record |

## Results

### Real GA4 integration (dedicated demo property)

The checks were made by capturing the browser's network requests and comparing them with
the ledger. The full log is in [docs/ga4_verification_log.md](docs/ga4_verification_log.md).

- `view_item`, `add_to_cart`, `begin_checkout`, and `purchase` each reached GA4 exactly once.
  Reloading the confirmation page sent no second purchase; the audit records that attempt
  as `suppressed_duplicate`.
- The purchase's transaction ID, value, tax, shipping, currency, line items, and session ID
  matched the ledger record exactly.
- **Defect found and fixed.** Custom parameters named `campaign_source`, `campaign_medium`,
  and `campaign_name` were rewritten by the Google tag into GA4's reserved attribution
  fields (`cs`/`cm`/`cn`). They did not arrive as custom data, and they would have
  overridden session attribution. The parameters were renamed to `adsignal_campaign_*`, and
  the fix was verified on the next container version.
- **Pending:** reconciliation of the test orders against the BigQuery daily export, which
  is waiting for the first export to land.

### Offline evaluation (synthetic fixtures)

`make evaluate` uses seed 20261224: 1,000 transactions across 3 advertisers, 727 clean
controls, and 8 fault classes.

| Metric | Result |
| --- | --- |
| Micro precision / recall | 1.00 / 1.00 |
| False positives on clean controls | 0 |
| Reconciliation accuracy, eligible transactions (n = 919) | 1.00 |
| Engine runtime | about 2.5 ms per advertiser (about 333 transactions) on a laptop |

The faults and the rules were written by the same person, so these scores show that the
rules behave as specified. They are not evidence of accuracy on messy production data.

## Screenshots

| Agency overview | Transaction drill-down |
| --- | --- |
| ![Overview of three advertisers with state bars, match rate, and value gap](docs/images/dashboard-overview.png) | ![Finding with hypothesis and fix, order panel, and timeline of ledger, audit, and analytics records](docs/images/dashboard-transaction.png) |

| Storefront | Checkout |
| --- | --- |
| ![Bookshop catalog with category filters](docs/images/storefront-catalog.png) | ![Checkout with placeholder fields, campaign context, and totals](docs/images/storefront-checkout.png) |

## Tech stack

| Layer | Tools |
| --- | --- |
| Frontend | React 19, TypeScript, Vite, React Router, dependency-free SVG charts |
| Backend | Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2 |
| Data | PostgreSQL (local Docker) or SQLite, BigQuery Sandbox, GA4 BigQuery export |
| Tagging | Google Tag Manager (importable container), GA4, basic consent mode |
| Testing | pytest, Vitest, Playwright |

## Getting started

Requirements: Python 3.11+, Node 20+. Docker is optional; every command accepts `DB=sqlite`.

```bash
make setup                 # Python venv, npm install, Playwright Chromium
make keys                  # local API keys (git-ignored); prints the agency key once
make db                    # PostgreSQL in Docker (or append DB=sqlite to the commands below)
make seed                  # generate and load the 1,000-transaction synthetic dataset
make validate              # reconcile the fixtures as of 2026-12-20T12:00Z
make api                   # API at http://127.0.0.1:8000 (OpenAPI docs at /docs)
make web                   # app at http://127.0.0.1:5173
make web-https             # same app over HTTPS (self-signed), needed for GTM Preview
```

Open the app, pick a demo store, and place orders. Then open `/dashboard`, paste the agency
key, and switch between **Synthetic fixtures** and **GA4 export**.

Add `?fault=<name>` to any storefront URL in development to inject a browser-side defect
(`duplicate_purchase`, `missing_currency`, `wrong_transaction_id`, `missing_tag_trigger`,
`lost_campaign_context`, `incorrect_revenue`). A banner shows the active fault. The backend
is never told which fault is active.

Connecting your own GA4 property, GTM container, and BigQuery Sandbox (no billing account)
is covered in [docs/gcp_setup.md](docs/gcp_setup.md).

## Testing

```bash
make test        # 61 backend tests (pytest) and 7 frontend unit tests (Vitest)
make e2e         # 26 Playwright tests against an isolated SQLite backend
make evaluate    # detector precision/recall on the synthetic dataset
```

| Suite | Coverage |
| --- | --- |
| `backend/tests/test_engine.py` | Every state and rule, window boundaries, amount tolerance, tenant isolation |
| `backend/tests/test_fixtures_golden.py` | Determinism, golden counts and amounts, precision/recall, delayed batch arrival |
| `backend/tests/test_api.py` | Server-side pricing, rejection of personal data, storefront and agency tenant isolation, refunds, reports |
| `backend/tests/test_config.py` | Config validation and onboarding an advertiser from a new YAML file |
| `backend/tests/test_normalize.py` | GA4 export row normalization, including `bq --format=json` string values |
| `frontend/e2e/journeys.spec.ts` | 3 advertisers × consent granted/denied, reload, refund, campaign entry, and 3 browser faults; dashboard drill-down |

## Repository layout

```
backend/adsignal/
  reconciliation/   engine.py, rules.py, types.py   pure Python, no DB dependency
  api/              FastAPI routes and request schemas
  fixtures/         deterministic generator with fault injection
  normalize.py      GA4 export rows → normalized events
  evaluation.py     precision/recall against ground truth
config/advertisers/ one validated YAML file per advertiser
fixtures/           fault manifest (read only by the generator and evaluator)
frontend/src/
  measurement/      consent, campaign context, event contract, emitter with reload guard
  store/            demo storefront
  dashboard/        agency dashboard
gtm/                importable GTM container
sql/bigquery/       sandbox-safe extract, normalization view, reconciliation query
scripts/            key generation, GTM container builder, BigQuery load/extract
docs/               measurement plan, architecture, setup, handoff pack
```

## Design decisions

- **Deterministic rules, no ML or LLM.** Revenue and measurement correctness need
  explanations an engineer can verify, and results that repeat exactly.
- **The tenant comes from the API key, never from the request.** Storefront keys are bound
  to one advertiser. Agency keys carry an explicit allowlist, and unknown tenants return
  404 so callers can't probe which advertisers exist.
- **No personal data.** The order API rejects unknown fields, and the browser's event
  contract rejects unexpected parameters before anything is pushed. The checkout form
  fields are fixed placeholders that are never sent.
- **The same value definition on both sides.** Some advertisers count GA4 `value` as the
  items subtotal and others as the order total. The engine compares using the advertiser's
  own definition and keeps tax, shipping, and refunds separate.
- **Pending is not missing.** A transaction counts as missing only after its configured
  delivery window closes. Consent-denied orders are excluded rather than counted as lost.
- **Zero cloud spend by design.** Everything runs locally. BigQuery runs as an unbilled
  sandbox, and the load script refuses to run against a project with billing enabled.

## Limitations and roadmap

- Real GA4 numbers cover a small set of manually verified test orders. Export-based
  reconciliation is pending the first daily export.
- No currency conversion; each advertiser reconciles in its own currency.
- Tables are created at startup. A migration tool such as Alembic is needed before any
  schema change to data worth keeping.
- **Planned:** an optional Google Ads API connector limited to test accounts. It would
  refuse changes outside an allowlist, create paused campaigns from config, and detect
  config drift.

## Documentation

| Document | Purpose |
| --- | --- |
| [Architecture](docs/architecture.md) | Components, data separation, states, API |
| [Measurement plan](docs/measurement_plan.md) | Event contract, value definitions, delivery windows, validation methods |
| [GTM tag mappings](docs/handoff/tag_mappings.md) | Variables, triggers, tags, common defects |
| [Incident runbook](docs/handoff/incident_runbook.md) | Step-by-step triage when orders and analytics disagree |
| [Onboarding checklist](docs/handoff/onboarding_checklist.md) | Adding an advertiser, with a timing log |
| [Case study](docs/handoff/case_study.md) | Before/after troubleshooting template with a synthetic example |
| [GA4 verification log](docs/ga4_verification_log.md) | Record of real-platform checks |
| [Google setup](docs/gcp_setup.md) · [Cost and cleanup](docs/cost_and_cleanup.md) | GA4, GTM, BigQuery Sandbox, teardown |
