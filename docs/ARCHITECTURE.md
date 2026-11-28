# Architecture

## System

```mermaid
flowchart LR
    subgraph Browser
      UI[Next.js app<br/>inbox · case view · autonomy · memory · audit · evals]
    end
    subgraph web [web :3000]
      NX[Next.js server<br/>/api/* proxy]
    end
    subgraph api [api :8000 · FastAPI]
      R[Routers<br/>auth · roles · SSE · rate limits]
      G[LangGraph runner<br/>background workers]
      GW[LLM gateway<br/>PII mask → provider → usage]
    end
    subgraph db [(Postgres 16)]
      ERP[erp.*<br/>vendors · POs · GRNs · ledger]
      AP[ap.*<br/>cases · artifacts · memory · users]
      AU[audit.audit_event<br/>append-only, hash chain]
      CK[LangGraph checkpoints]
    end
    LLM[(Anthropic / Gemini / Groq / Ollama<br/>or offline mock)]
    UI --> NX --> R --> G
    G --> GW --> LLM
    G --> ERP & AP & AU & CK
    R --> AP & AU
```

The browser only talks to Next.js; Next proxies `/api/*` to FastAPI, so the session cookie is
first-party and nothing secret reaches the client bundle.

## Agent graph

```mermaid
stateDiagram-v2
    [*] --> intake
    intake --> matcher: extracted
    intake --> writer: extraction failed
    matcher --> policy
    policy --> writer
    writer --> executor: auto_execute (L2 clean / L3 minor)
    writer --> record: L0
    writer --> human_review: otherwise
    human_review --> executor: approve
    human_review --> record: reject
    human_review --> matcher: edit (re-match)
    executor --> record
    record --> [*]
```

`human_review` calls `interrupt()`; the case waits in the Postgres checkpointer
(`thread_id = case_id`) and survives API restarts. The API resumes it with
`Command(resume=HumanAction)` after a server-side role check.

| Agent | DAOX | LLM | Job |
|---|---|---|---|
| Intake | D | extraction (masked text) | PDF text, QR + JWT verify, bank regex, extraction, deterministic re-validation, ERP context |
| Matcher | A | only to pick among ≤ 5 ambiguous candidates | item code / alias / fuzzy matching, GRN allocation, all §7 rules |
| Policy | A | no | pure `decide(match, policy, level)` |
| Writer | O | summary, explanations, vendor email | never changes a number or a decision |
| Executor | X | no | re-checks policy and approver, idempotent posting, payment release, notification |

Every node writes `agent.step.started` / `agent.step.completed` audit events with duration,
model, LLM-call count and a summary; the UI timeline is built from them.

## Where each invariant lives

| Invariant (SPEC §4) | Enforced in | Tested by |
|---|---|---|
| 1. LLM never decides amounts/matches | `domain/*` is pure Decimal code; LLM schemas return strings; disambiguation re-verified (HSN, UoM) | `test_rules.py`, `test_no_float.py` |
| 2. Re-validate extracted numbers | `domain/validation.py` (grounding, reconciliation, confidence) | `test_rules.py`, eval |
| 3. Critical never auto-executed | `domain/policy.py`, Executor re-check | `test_policy_table.py` (every code × level), eval gate |
| 4. Executor re-checks | `agents/executor.py::precheck` | `test_executor_blocks_clerk_on_critical…` |
| 5. Idempotent posting | `ON CONFLICT (idempotency_key) DO NOTHING` | `test_duplicate_posting_impossible` |
| 6. No PII to the LLM | `llm/gateway.py::llm_call` masks every input | `test_prompt_sent_to_provider_contains_no_raw_pii` |
| 7. Append-only audit | DB trigger + hash chain, `/audit/verify` | `test_audit_chain_verifies_and_is_append_only`, `test_tampering_is_detected_by_verify` |
| 8. Memory can't override rules | tolerance hints tighten only; aliases go through the same rules | `test_tolerance_memory_only_tightens`, `test_memory_alias_learned_once_then_revoked` |
| 9. No secrets in repo | env-only config, gitleaks in pre-commit + CI, private test key git-ignored | CI |

## Data model

Three schemas: `erp` (mock ERP; only the Executor writes `ap_ledger_entries` and
`payment_status`), `ap` (cases and their artifacts, users, agent profile, memory, LLM usage) and
`audit` (one append-only table). See `api/app/db/models.py` and
`api/alembic/versions/0001_initial_schema.py`.

Case status: `received → extracting → matching → deciding → awaiting_approval →
(approved → posted) | rejected | observed | failed`.

## Code map

```
api/app/domain     pure rules: money, GST, GSTIN, validation, exceptions, matching, policy
api/app/ingest     pdfplumber text, QR (pypdfium2 + zxing-cpp), e-invoice JWT, template parser
api/app/llm        gateway (only path to providers), providers, mock, versioned prompts
api/app/pii        Presidio recognisers + guard
api/app/agents     LangGraph nodes, routing, runner, checkpointer wiring
api/app/erp        repository interface, Postgres and in-memory implementations
api/app/audit      hash-chained log + verify CLI
api/app/memory     governed memory service
api/app/api        FastAPI routers, auth deps, problem+json, SSE
web/               Next.js App Router UI
scripts/           data generator, seed, eval
```
