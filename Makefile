PY := backend/.venv/bin/python
# Use SQLite when Docker isn't running:  make api DB=sqlite
DB ?= postgres
ifeq ($(DB),sqlite)
DBURL := sqlite:///./adsignal_dev.sqlite3
else
DBURL := postgresql+psycopg://adsignal:adsignal_local_dev@127.0.0.1:5432/adsignal
endif

.PHONY: setup keys db fixtures evaluate seed validate api web web-https test e2e check

setup:            ## create venv, install backend + frontend deps, Playwright Chromium
	cd backend && python3.11 -m venv .venv && .venv/bin/pip install -q -e ".[dev]"
	cd frontend && npm install && npx playwright install chromium

keys:             ## generate local API keys (prints the agency key once)
	$(PY) scripts/generate_dev_keys.py

db:               ## start local PostgreSQL
	docker compose up -d postgres

fixtures:         ## generate the deterministic 1,000-transaction synthetic dataset
	cd backend && .venv/bin/python -m adsignal.cli generate-fixtures

evaluate: fixtures ## offline precision/recall against fixture ground truth
	cd backend && .venv/bin/python -m adsignal.cli evaluate

seed: fixtures    ## load fixtures into the database
	cd backend && DATABASE_URL=$(DBURL) .venv/bin/python -m adsignal.cli seed-fixtures

validate:         ## run validation on fixtures at the manifest as_of
	cd backend && DATABASE_URL=$(DBURL) .venv/bin/python -m adsignal.cli run-validation --as-of 2026-12-20T12:00:00Z

api:              ## run the API on :8000
	cd backend && DATABASE_URL=$(DBURL) .venv/bin/uvicorn adsignal.api.main:app --reload --host 127.0.0.1 --port 8000

web:              ## run the storefront + dashboard on :5173
	cd frontend && npm run dev

web-https:        ## same, over HTTPS with a self-signed cert (for GTM Preview / Tag Assistant)
	cd frontend && VITE_DEV_HTTPS=1 npm run dev

test:             ## backend + frontend unit tests
	cd backend && .venv/bin/pytest
	cd frontend && npm test

e2e:              ## 24 Playwright browser journeys (isolated SQLite backend)
	cd frontend && npm run e2e

check: test e2e
	cd backend && .venv/bin/python -m adsignal.cli validate-config
	cd frontend && npm run typecheck
