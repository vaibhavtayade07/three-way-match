# Three-Way Match Agent — developer commands (SPEC §22).
UV      ?= uv
API     := $(UV) run --project api
NPM     ?= npm

.PHONY: up down seed data test test-web lint eval eval-live audit-verify dev-api dev-web fmt

up:            ## docker compose up --build (mock mode, no key needed)
	docker compose up --build

down:
	docker compose down

seed:          ## migrate + load mock ERP and demo users
	$(API) python scripts/seed.py

data:          ## regenerate the golden set from the seed (identical output)
	$(API) python scripts/generate_data.py --seed 42 --out data/golden

test:          ## backend unit + integration tests (mock mode; needs `docker compose up -d db`)
	cd api && $(UV) run pytest -q --cov=app/domain --cov=app/agents --cov-report=term-missing

test-web:      ## Playwright smoke test (needs the stack running on :3000)
	cd web && npx playwright test

lint:          ## ruff + mypy + eslint + tsc
	$(API) ruff check .
	$(API) ruff format --check .
	cd api && $(UV) run mypy app
	cd web && npx eslint . && npx tsc --noEmit

fmt:
	$(API) ruff format .
	$(API) ruff check . --fix

eval:          ## mock-mode eval; writes docs/EVAL.md + data/eval/latest.json; fails on gate breach
	$(API) python scripts/run_eval.py

eval-live:     ## real-provider eval (manual; needs LLM_PROVIDER + key)
	$(API) python scripts/run_eval.py --live

audit-verify:  ## recompute the audit hash chain
	cd api && $(UV) run python -m app.audit.verify

dev-api:
	cd api && $(UV) run uvicorn app.main:app --reload --port 8000

dev-web:
	cd web && $(NPM) run dev
