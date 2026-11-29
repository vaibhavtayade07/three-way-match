# Design decisions

Non-obvious choices made while building to `SPEC.md`. Each entry: the decision, why, and what
it costs.

## D-001 Deterministic routing, not an LLM supervisor

The LangGraph graph (`api/app/agents/graph.py`) is an explicit `StateGraph` with conditional
edges written as small pure functions (`route_after_intake`, `route_after_writer`,
`route_after_human`).

**Why.** Routing decides whether money moves. It must be testable with plain inputs,
reproducible from the audit trail and impossible to talk into a different path. An LLM
supervisor adds latency, cost and a prompt-injection surface (invoice text is attacker
controlled) for no gain: the next step is always fully determined by the state.

**Cost.** New paths need code changes. That is the point.

## D-002 Graph state is JSON dicts, not Pydantic objects

`CaseState` values are `model_dump(mode="json")` dicts; nodes parse what they need with
`get_model()`.

**Why.** The Postgres checkpointer then never has to deserialise app classes (no pickling, no
allow-list drift between versions) and every `Decimal` is stored as a string, so no float can
sneak in through the checkpoint.

## D-003 Extraction failure vs supplier arithmetic error

Two different problems are kept apart:

- `EXTRACTION_UNCERTAIN` (critical): we cannot trust what was read — a required field missing,
  confidence below `min_extraction_confidence`, QR item count ≠ extracted lines, an invalid QR
  signature, or a number that **does not appear in the document text** (grounding check).
- `ARITHMETIC_ERROR` (minor/major): every number was read faithfully, but the supplier's own
  sums do not reconcile.

**Why.** SPEC §4.2 says failed validation of LLM-extracted numbers must go to a human. The
grounding check is the deterministic signal that separates "the LLM misread" from "the
supplier miscalculated", so we don't hold every supplier typo as critical.

## D-004 Bank details never come from the LLM

Account number and IFSC are pulled by regex from the raw text before masking
(`app/ingest/bank.py`); the LLM extraction schema has no bank fields at all. The
`BANK_DETAIL_CHANGE` exception never includes the values in its message or details.

## D-005 PII guard: Presidio with a tokeniser-only spaCy pipeline

`PiiGuard` uses Presidio's analyzer and anonymizer with custom recognisers (PAN, IFSC, bank
account in context, Indian phone, email, context-anchored person names). The NLP engine is
`spacy.blank("en")` by default; `PII_USE_NER=true` switches to `en_core_web_sm` if installed.

**Why.** Statistical NER mislabels part descriptions ("Brake Pad", "Taper Roller") as persons
and masks them, which corrupts extraction. Person names on invoices appear next to a context
word (Contact, Attn, Signatory, Mr./Ms.), which a recogniser catches reliably. The blank
pipeline also avoids a 500 MB model download in Docker and CI.

**Test.** `test_prompt_sent_to_provider_contains_no_raw_pii` feeds every PII type through the
gateway and inspects what the (mock) provider received. A second check proves masking never
changes the parse of any golden invoice (e.g. it once masked "Total" after "Authorised
Signatory", which silently dropped a total; the recogniser now requires a colon and stays on
one line).

**Note.** A PAN is embedded in every GSTIN (characters 3–12). GSTIN is allowed through
(SPEC §4.6), so the PAN substring inside it is too; a standalone PAN is always masked.

## D-006 Structured output on Anthropic uses JSON schema, not tool calling

`providers.structured()` uses `method="json_schema"` for Anthropic. Current Claude models
reject a forced `tool_choice`, which LangChain's default function-calling mode sends. All LLM
schemas return numbers as **strings**; the gateway converts them to `Decimal`, so a float can
never come back from a model. No sampling parameters are sent (Sonnet 5.5 rejects non-default
ones).

## D-007 Two CGST/SGST rounding conventions are accepted

`half = q2(taxable × rate/2 / 100)` and `half = q2(q2(taxable × rate / 100) / 2)` differ by a
paisa on some amounts, and both are common on real invoices. The arithmetic check accepts
either, so a valid invoice is not flagged for a rounding convention.

## D-008 Policy decision table

`decide()` maps (exceptions, autonomy level) to an outcome and an `auto_execute` flag:

| Situation | Outcome | auto_execute |
|---|---|---|
| L0 | `OBSERVED` | never |
| any critical | `REJECT_RECOMMENDED` if duplicate or missing PO, else `HOLD_FOR_REVIEW` | never |
| any major | `HOLD_FOR_REVIEW` | never |
| only minor | `APPROVE_WITH_NOTE` | L3 only |
| clean (info allowed) | `AUTO_APPROVE` | L2, L3 |

L1 produces the same outcomes but never auto-executes. `PARTIAL_DELIVERY` is informational and
does not block a clean match (SPEC §7). The approver is the owner for any critical exception or a
grand total above `clerk_approval_limit`; otherwise a clerk.

## D-009 Clerk limits apply to reject as well as approve

SPEC §3 says clerks approve/reject "below the clerk approval limit". Clerks may still use *Edit
match* on any case they can see (it re-runs matching and moves no money). Auditors cannot act.

## D-010 Executor re-check (defence in depth)

Before posting, the Executor reloads the policy file, re-runs `decide()` and re-checks the
approver's role against `required_approver()`. A resumed graph with a clerk approving a critical
case is blocked here even if the API check were bypassed (tested in
`test_executor_blocks_clerk_on_critical_even_if_graph_is_resumed`).

## D-011 Idempotency and duplicates

Postings use `INSERT … ON CONFLICT (idempotency_key) DO NOTHING`. Re-running or re-approving a
case returns `already_posted` instead of creating a second entry. Separately, duplicate
*detection* looks at prior ledger postings and at in-flight cases of the same vendor (not at
rejected/failed/observed ones).

## D-012 Golden-set duplicates bill history

The 12 "historical" invoices are pre-loaded ledger postings with their PO allocations. The five
duplicate scenarios re-bill those, so their ground truth is `DUPLICATE_INVOICE` **and**
`QTY_OVER_BILLED`, which is what a real duplicate looks like. Every other golden invoice has its
own PO, so the golden set can be evaluated in any order.

## D-013 Reproducible data with a private test key

`make data` regenerates byte-identical PDFs when the git-ignored private e-invoice test key
(`data/keys/test_einvoice_private.pem`) is present; otherwise a new key pair is created and the
truth files and ERP seed are still identical. ReportLab runs with `invariant=1`. Deriving the
key from the seed would amount to committing the private key, which SPEC §5.7 forbids.

## D-014 Mock writer uses Jinja2 templates

In mock mode the Writer renders `app/llm/templates/*.j2`, so the demo and the eval run with no
network access. When a real LLM fails after retries, `fallback_writeup()` produces a plain
template summary and the case continues.

## D-015 Session cookies via Starlette `SessionMiddleware`

Signed (itsdangerous), `HttpOnly`, `SameSite=Lax`, 8-hour lifetime, `Secure` behind
`COOKIE_SECURE=true`. Passwords are argon2-hashed. The browser only talks to Next.js, which
proxies `/api/*` to FastAPI, so the cookie is first-party and no API URL or key reaches the
client bundle.

## D-016 SSE by polling the audit table

`GET /cases/{id}/events` streams new `audit_event` rows for the case (polling every 0.5 s). The
audit log is already the source of truth for the timeline, it works across worker processes
without a broker, and it naturally replays history to a late subscriber. The upload page falls
back to polling if SSE is unavailable.

## D-017 Memory application points

`description_alias` and `tolerance_hint` are applied in the Matcher; `extraction_hint` is passed
to the extraction prompt (vendor resolved from GSTINs visible in the raw text). Tolerance hints
are validated twice (on proposal and on acceptance) to only ever tighten policy. Expiry is
checked at read time, so no scheduler is needed.

## D-018 Sidebar collapses below 2xl

At 1280 px the three-panel case view needs the space; the sidebar shows icons only below the
`2xl` breakpoint and the case grid uses fixed side columns.

## D-019 Default autonomy is L1

New installations start at L1 (Suggest): every case waits for a human. The owner raises it in
the UI, with an audited reason. This is the conservative default for a system that moves money.

## D-020 PDFium calls are serialised with a process-wide lock

Cases run on a 4-thread worker pool, and PDFium (via `pypdfium2`) is not thread-safe: two
invoices rendered at once segfaulted the API process. `app/ingest/qr.py` holds one lock while
it opens and renders pages; QR decoding (zxing-cpp) runs outside the lock. Rendering is a small
share of case time, so the lock costs little throughput.
