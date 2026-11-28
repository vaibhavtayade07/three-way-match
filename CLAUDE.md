# Coding-agent rules

`SPEC.md` is the single source of truth. Read it before changing anything.

- Hard invariants (SPEC §4) must never be relaxed. Each has tests; keep them green.
- `api/app/domain` is pure: no DB, network or LLM. Money is `Decimal` only (`app.domain.money`).
- Only `api/app/llm/gateway.py` talks to LLM providers. Every call is PII-masked first.
- Only `api/app/agents/executor.py` writes `erp.ap_ledger_entries` / `erp.payment_status`.
- `audit.audit_event` is append-only (DB trigger). Never add UPDATE/DELETE paths.
- Record non-obvious choices in `docs/DECISIONS.md`; ambiguities in `docs/OPEN_QUESTIONS.md`.
- Before finishing: `make lint` and `make test` (or the `uv run` equivalents in the Makefile).
