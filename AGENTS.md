# AGENTS.md

Same rules as `CLAUDE.md`. Short version:

1. Read `SPEC.md` first; build and change things milestone by milestone (§17).
2. Never relax the hard invariants in SPEC §4.
3. Keep `api/app/domain` pure and float-free.
4. LLM access only through `api/app/llm/gateway.py`; ERP writes only from `api/app/agents/executor.py`.
5. Run `make lint` and `make test` before declaring work done.
