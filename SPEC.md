# Three-Way Match Agent — Build Specification

> A governed team of AI agents that performs accounts-payable three-way matching
> (Purchase Order ↔ Goods Receipt Note ↔ Supplier Invoice) for an Indian
> manufacturing company, with a human owner, an autonomy dial, an append-only
> audit trail, PII masking, governed memory and a measured evaluation suite.

This file is the single source of truth for building the project. A coding agent
should read it fully before writing code, build milestone by milestone (§17), and
not move to the next milestone until the current one's acceptance criteria pass.

---

## 0. How a coding agent should use this file

1. Read §1–§4 to understand the problem and the hard rules.
2. Read §17 (milestones) and work strictly in that order.
3. Every milestone ends with tests passing (`make test`) and lint clean (`make lint`).
4. When this spec is silent, choose the simplest option that keeps the hard
   invariants in §4 true, and record the decision in `docs/DECISIONS.md`.
5. Never invent requirements that contradict this file. If something here is
   ambiguous, write the question into `docs/OPEN_QUESTIONS.md` and pick the safer
   option.

---

## 1. Problem

Before a company pays a supplier, the accounts-payable (AP) team checks that three
documents agree:

| Document | Question it answers | Source |
|---|---|---|
| Purchase Order (PO) | What did we order, at what price? | ERP |
| Goods Receipt Note (GRN) | What actually arrived and was accepted? | ERP (stores) |
| Supplier Invoice | What is the supplier charging? | PDF from supplier |

Mismatches are common: wrong price, billed for more than received, wrong GST,
duplicate invoices, arithmetic errors, changed bank details (a fraud signal). Today
an AP clerk does this by hand in spreadsheets and email.

**Goal:** agents do the retrieval, matching, policy checks, write-up and posting.
A named human owner decides how much the agents may do on their own, approves
exceptions, and is answerable for the outcome.

### 1.1 Audience
This is a portfolio project for an AI-engineer application to an enterprise
agent company (Python + LangGraph agents, Next.js + React product). It must look
and behave like a small production system, not a notebook demo.

### 1.2 Success criteria (what "done" means)
- `docker compose up` on a fresh clone works **with no API key** (mock mode) and
  shows the full flow end to end in the browser.
- With a real LLM key, invoices are processed with real extraction and write-ups.
- `docs/EVAL.md` reports measured numbers on a committed golden set, and the
  false auto-approval rate on critical exceptions is **0**.
- A 2–3 minute demo video is linked from the README.

---

## 2. Scope

### 2.1 In scope
- Ingest supplier invoice PDFs (text-based PDFs) and Indian GST e-invoice QR codes.
- Mock ERP in Postgres: vendors, POs, GRNs, AP ledger.
- Deterministic three-way matching and GST checks.
- Policy engine driven by a versioned YAML file.
- Agent pipeline in LangGraph with a human-approval interrupt.
- Autonomy dial L0–L3 (L4 visible but disabled, see §6).
- Approval inbox and case view in Next.js.
- Append-only, hash-chained audit log.
- PII masking before any LLM call.
- Governed memory (owner, scope, expiry) learned from human corrections.
- Synthetic data generator and golden evaluation set.
- Mock LLM mode, real LLM mode (Anthropic / Gemini / Groq / Ollama).
- Docker Compose, CI, tracing.

### 2.2 Out of scope (non-goals)
- OCR of scanned/photographed invoices (stretch goal only, §18).
- Real ERP connectors (SAP, Oracle, Tally). The mock ERP is behind an interface
  so a real connector could be added later.
- Actual payments or bank integration. "Execution" means posting to the mock AP
  ledger and releasing/holding payment status.
- Multi-tenancy. Single company, multiple users with roles.
- Kubernetes, microservices, message queues.
- CrewAI / AutoGen / other agent frameworks. LangGraph only.

---

## 3. Users and roles

| Role | Who | Can do |
|---|---|---|
| `ap_clerk` | AP team member | Upload invoices, view cases, approve/reject exceptions **below** the clerk approval limit, add comments |
| `ap_owner` | Named human owner of the agent (e.g. AP Manager) | Everything a clerk can, plus: approve any amount, change autonomy level, edit/revoke memory, edit policy |
| `auditor` | Internal audit | Read-only access to cases, audit log, evals. Cannot act |

Seed users (demo only, passwords from `.env`, never hard-coded):
`clerk@demo.local`, `owner@demo.local`, `auditor@demo.local`.

The agent itself has an identity: `agent:three-way-match`, with a display name
("Matcha"), an owner (`owner@demo.local`), a description and a current autonomy
level. This is shown in the UI header.

---

## 4. Hard invariants (must never be violated)

These are enforced in code **and** covered by tests. A coding agent must not
relax them.

1. **The LLM never decides an amount, a quantity, a tax value or a match result.**
   All money and quantity math is deterministic Python using `decimal.Decimal`
   (never `float`). The LLM only: extracts fields from text, disambiguates line
   descriptions among pre-filtered candidates, and writes explanations/emails.
2. **Every LLM-extracted number is re-validated deterministically** (line totals
   sum, tax = taxable × rate, totals reconcile). Failure → `EXTRACTION_UNCERTAIN`
   → human review.
3. **Critical exceptions are never auto-executed at any autonomy level:**
   `DUPLICATE_INVOICE`, `BANK_DETAIL_CHANGE`, `VENDOR_MISMATCH`, `MISSING_PO`,
   `EXTRACTION_UNCERTAIN`, and any invoice above `hard_cap_amount` in policy.
4. **The executor re-checks policy immediately before posting** (defence in depth).
   It does not trust the upstream decision alone.
5. **Posting is idempotent.** Each posting has an idempotency key
   (`vendor_id + invoice_number + invoice_date`). Re-running a case cannot
   double-post.
6. **No PII reaches the LLM.** Bank account numbers, IFSC, PAN, phone numbers,
   emails and personal names in free text are masked before any LLM call (§10).
   GSTIN is a business identifier and may be sent.
7. **The audit log is append-only.** No UPDATE or DELETE is possible on
   `audit_event` (database trigger + test). Every agent step, human action,
   autonomy change, memory change and posting writes an event.
8. **Memory cannot override hard rules.** Memory can only adjust soft hints
   (e.g. extraction hints, per-vendor tolerance *within* policy maxima).
9. **No secrets in the repo.** All keys come from environment variables. Mock mode
   is the default and needs no key.

---

## 5. Domain model

### 5.1 Vendor master
| Field | Type | Notes |
|---|---|---|
| id | UUID | |
| code | str | e.g. `V-1001` |
| legal_name | str | |
| gstin | str | 15 chars, validated (§5.6) |
| state_code | str | first 2 digits of GSTIN |
| pan | str | **PII-masked for LLM**; derived from GSTIN chars 3–12 |
| bank_account_number | str | **PII** |
| bank_ifsc | str | **PII** |
| payment_terms_days | int | e.g. 30, 45, 60 |
| is_active | bool | |

### 5.2 Purchase Order
Header: `po_number`, `vendor_id`, `po_date`, `currency` (INR only),
`buyer_gstin`, `ship_to_state_code`, `status` (`open|partially_received|closed`).

Line: `line_no`, `item_code`, `description`, `hsn_code`, `uom`
(`NOS|KG|MTR|LTR|SET`), `qty_ordered`, `unit_price`, `gst_rate`
(0, 5, 12, 18, 28).

### 5.3 Goods Receipt Note
Header: `grn_number`, `po_number`, `received_date`, `warehouse`.

Line: `po_line_no`, `item_code`, `qty_received`, `qty_accepted`, `qty_rejected`,
`rejection_reason` (nullable).

A PO line can have multiple GRNs (partial deliveries).

### 5.4 Supplier Invoice (extracted)
Header: `invoice_number`, `invoice_date`, `supplier_gstin`, `buyer_gstin`,
`place_of_supply_state_code`, `po_reference` (nullable — suppliers often omit it),
`irn` (nullable), `bank_account_number` (nullable), `bank_ifsc` (nullable),
`subtotal_taxable`, `cgst_total`, `sgst_total`, `igst_total`, `round_off`,
`grand_total`.

Line: `line_no`, `description`, `hsn_code`, `qty`, `uom`, `unit_price`,
`taxable_value`, `gst_rate`, `cgst_amount`, `sgst_amount`, `igst_amount`,
`line_total`.

Each extracted field carries `source` (`qr|pdf_text|llm`) and `confidence`
(0–1).

### 5.5 GST rules (India)
- Intra-state supply (supplier state code == place of supply): CGST + SGST, each
  = rate / 2.
- Inter-state supply: IGST = full rate.
- `taxable_value = qty × unit_price` (rounded to 2 dp, ROUND_HALF_UP).
- `tax_amount = taxable_value × rate / 100` (2 dp, ROUND_HALF_UP).
- Invoice `round_off` must be within ±₹1.00.
- GST rate on the invoice line must equal the PO line rate.

### 5.6 Validation patterns
```
GSTIN : ^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$
PAN   : ^[A-Z]{5}\d{4}[A-Z]$
IFSC  : ^[A-Z]{4}0[A-Z0-9]{6}$
```
GSTIN check digit: implement the official mod-36 checksum and test it.

### 5.7 GST e-invoice QR
The QR on an Indian e-invoice holds a signed JWT whose payload includes
`SellerGstin`, `BuyerGstin`, `DocNo`, `DocTyp`, `DocDt`, `TotInvVal`, `ItemCnt`,
`MainHsnCode`, `Irn`, `IrnDt`.

- Decode the QR (`pyzbar` or `zxing-cpp`) from the rendered PDF page.
- Decode the JWT payload. If `EINVOICE_PUBLIC_KEY_PATH` is set, verify the
  signature; synthetic data is signed with a test key committed under
  `data/keys/test_einvoice_public.pem` (the private test key is generated at
  data-generation time and **not** committed).
- QR fields take precedence over PDF text for header fields. A disagreement
  between QR and PDF text is itself an exception (`QR_TEXT_MISMATCH`, major).
- The QR has no line items; lines always come from PDF text.

---

## 6. Autonomy levels

The owner sets the level in the UI. Every change is audited with reason text.

| Level | Name | Behaviour in this system |
|---|---|---|
| L0 | Observe | Agents run matching and write findings. **No posting, no emails.** Every case ends in `observed` |
| L1 | Suggest | Agents prepare the decision, posting and email draft. **Every case** waits for human approval |
| L2 | Act and notify | **Clean matches** (zero exceptions) are posted automatically and the owner is notified. Any exception waits for a human |
| L3 | Act within policy | Clean matches **and** minor exceptions within policy tolerance are posted automatically (with a note). Major/critical exceptions wait for a human |
| L4 | Full autonomy | **Shown but disabled** in the UI with the text: "Not enabled: requires 90 days at L3 with zero overturned decisions." This demonstrates judgment |

Critical exceptions (§4.3) always wait for a human, regardless of level.

---

## 7. Exceptions catalogue

| Code | Severity | Detection rule (deterministic) |
|---|---|---|
| `PRICE_VARIANCE` | minor/major | `|inv_unit_price − po_unit_price| / po_unit_price` > 0. Minor if within `price_tolerance_pct` **and** absolute line impact ≤ `price_tolerance_abs`; else major |
| `QTY_OVER_BILLED` | major | `inv_qty > sum(qty_accepted)` across GRNs for that PO line minus qty already invoiced |
| `PARTIAL_DELIVERY` | info | `sum(qty_accepted) < qty_ordered`; invoice matches what was received. Not a blocker |
| `REJECTED_GOODS_BILLED` | major | invoice qty includes GRN `qty_rejected` |
| `TAX_RATE_MISMATCH` | major | invoice line `gst_rate` ≠ PO line `gst_rate` |
| `TAX_SPLIT_ERROR` | major | CGST/SGST used for inter-state, or IGST used for intra-state |
| `ARITHMETIC_ERROR` | minor/major | line or header totals don't reconcile. Minor if total difference ≤ ₹1.00 |
| `QR_TEXT_MISMATCH` | major | QR header field ≠ PDF text field |
| `UNMATCHED_LINE` | major | invoice line cannot be matched to any PO line |
| `MISSING_GRN` | major | PO line matched but no GRN exists |
| `MISSING_PO` | **critical** | no PO found for vendor + reference/lines |
| `DUPLICATE_INVOICE` | **critical** | same vendor + same normalised invoice number, **or** same vendor + same grand total + invoice date within 7 days |
| `VENDOR_MISMATCH` | **critical** | supplier GSTIN not in vendor master, or GSTIN ≠ PO vendor's GSTIN, or GSTIN checksum invalid |
| `BANK_DETAIL_CHANGE` | **critical** | bank account/IFSC on invoice ≠ vendor master |
| `EXTRACTION_UNCERTAIN` | **critical** | any required field confidence < `min_extraction_confidence`, or post-extraction validation fails |
| `AMOUNT_ABOVE_CAP` | **critical** | `grand_total > hard_cap_amount` |

Invoice number normalisation: uppercase, strip spaces, `/`, `-`, leading zeros in
the numeric tail.

---

## 8. Policy

`policy/ap_policy.yaml` — versioned, loaded at startup, its hash is stored on every
case so decisions are reproducible.

```yaml
version: 1
currency: INR
price_tolerance_pct: 2.0          # percent
price_tolerance_abs: 5000.00      # rupees, per invoice
arithmetic_tolerance_abs: 1.00
min_extraction_confidence: 0.85
clerk_approval_limit: 200000.00   # clerks can approve up to this grand total
hard_cap_amount: 1000000.00       # above this, always human (owner)
duplicate_window_days: 7
critical_exceptions:
  - DUPLICATE_INVOICE
  - BANK_DETAIL_CHANGE
  - VENDOR_MISMATCH
  - MISSING_PO
  - EXTRACTION_UNCERTAIN
  - AMOUNT_ABOVE_CAP
```

Decision outcomes produced by the policy engine:
`AUTO_APPROVE` · `APPROVE_WITH_NOTE` · `HOLD_FOR_REVIEW` · `REJECT_RECOMMENDED` ·
`OBSERVED` (L0 only).

The policy engine is a pure function:
`decide(match_result, policy, autonomy_level, applied_memory) -> Decision`
with a full unit-test table covering every exception × every level.

---

## 9. Agent architecture (LangGraph)

### 9.1 Agents
Five named agents, each a LangGraph node (or subgraph) with a single job, typed
input/output (Pydantic), and an audit event on entry and exit.

| Agent | DAOX | Uses LLM? | Responsibility |
|---|---|---|---|
| **Intake** | D | Yes (extraction) | Parse PDF text, decode QR, extract invoice into `ExtractedInvoice`, validate arithmetic, fetch vendor/PO/GRN from ERP |
| **Matcher** | A | Only for ambiguous line descriptions | Match invoice lines to PO lines and GRNs, compute all variances, emit exceptions |
| **Policy** | A | No | Apply policy + autonomy level + memory → `Decision` |
| **Writer** | O | Yes | Human-readable case summary, per-exception explanation, vendor email draft (for exceptions) |
| **Executor** | X | No | Re-check policy, post to AP ledger (idempotent), set payment hold/release, send notifications |

### 9.2 Routing
Use an **explicit `StateGraph` with conditional edges**, not an LLM supervisor.
Routing is deterministic so it is testable and auditable. Document this choice in
`docs/DECISIONS.md` ("why not an LLM supervisor").

```
START
  └─► intake ──(extraction failed)──────────────────────────► writer ─► human_review
        │
        ▼
     matcher
        │
        ▼
     policy ──► writer ──┬─(decision = AUTO_APPROVE / APPROVE_WITH_NOTE
                         │   and autonomy allows)──────────► executor ─► record ─► END
                         ├─(L0)────────────────────────────► record ─► END
                         └─(otherwise)─► human_review (interrupt)
                                              │
                                   approve ───┼──► executor ─► record ─► END
                                   reject  ───┼──► record ─► END
                                   edit    ───┴──► matcher (re-run with human edits)
```

### 9.3 Graph state
```python
class CaseState(TypedDict):
    case_id: str
    invoice_file_id: str
    autonomy_level: Literal["L0", "L1", "L2", "L3"]
    policy_version_hash: str
    extracted: ExtractedInvoice | None
    erp_context: ErpContext | None        # vendor, PO(s), GRNs
    match: MatchResult | None              # line matches + exceptions
    applied_memory: list[MemoryRef]
    decision: Decision | None
    writeup: Writeup | None                # summary, explanations, email draft
    human_action: HumanAction | None       # approve/reject/edit + user + comment
    execution: ExecutionResult | None
    errors: list[str]
```

### 9.4 Human-in-the-loop
- `human_review` node calls LangGraph `interrupt()` with the payload the UI needs.
- State is persisted with the **Postgres checkpointer**; `thread_id = case_id`.
- The API resumes the graph with `Command(resume=HumanAction(...))`.
- A case survives API restarts while waiting for approval (test this).
- Role check on resume: clerk cannot approve above `clerk_approval_limit` or any
  critical exception; owner can.

### 9.5 Line matching algorithm (Matcher)
1. Candidate PO lines = lines on the referenced PO; if no reference, all open POs
   for the vendor.
2. Exact match on `item_code` if the invoice contains it.
3. Else score with `rapidfuzz.fuzz.token_set_ratio` on description + HSN equality
   bonus + unit-price proximity.
4. Score ≥ 90 → match. Score < 60 → `UNMATCHED_LINE`.
5. 60 ≤ score < 90 → ask LLM to pick among ≤ 5 candidates, returning
   `{candidate_line_no | null, confidence, reason}`. Then **deterministically**
   verify HSN and UoM agree; if not, treat as unmatched.
6. Allocate quantities against GRN accepted quantities, oldest GRN first, minus
   quantities already invoiced (track in `invoice_line_allocations`).
7. Produce variances and exceptions per §7.

---

## 10. PII guard

- Library: **Microsoft Presidio** (analyzer + anonymizer) with custom recognisers
  for PAN, IFSC, Indian bank account numbers (9–18 digits near "A/c", "Account"),
  Indian phone numbers, emails.
- Replace with stable placeholders per case: `<BANK_ACCT_1>`, `<IFSC_1>`,
  `<PAN_1>`. The mapping stays server-side and is never logged.
- Bank details needed for `BANK_DETAIL_CHANGE` are extracted by **regex before
  masking** and compared deterministically; the LLM never sees them.
- Every LLM call goes through one function `llm_call(...)` in
  `app/llm/gateway.py` that: masks input → calls provider → logs token usage and
  latency → returns typed output. No other module may import a provider SDK.
- Test: a fixture invoice containing every PII type; assert the prompt sent to
  the (mock) provider contains none of the raw values.

---

## 11. Governed memory

Table `agent_memory`:

| Field | Notes |
|---|---|
| id | |
| scope | `vendor` \| `global` |
| vendor_id | nullable |
| kind | `extraction_hint` \| `description_alias` \| `tolerance_hint` |
| content | JSON, e.g. `{"alias": "MS BOLT M8X40", "item_code": "BLT-0840"}` |
| created_from_case_id | case where a human correction produced it |
| created_by | user |
| owner | user answerable for it (default: agent owner) |
| created_at, expires_at | default expiry 180 days |
| status | `proposed` \| `active` \| `revoked` \| `expired` |

Rules:
- When a human edits a match or extraction, the system **proposes** a memory.
  It becomes `active` only when the owner accepts it.
- `tolerance_hint` may only **tighten**, never loosen beyond policy maxima.
- Every case lists the memory items it applied; the UI shows "Applied memory #12".
- Expired memory is ignored automatically (daily job or check at read time).

---

## 12. Data model (Postgres)

Schemas: `erp` (mock ERP), `ap` (this app), `audit`.

```
erp.vendors
erp.purchase_orders, erp.po_lines
erp.grns, erp.grn_lines
erp.ap_ledger_entries        -- postings made by the Executor
erp.payment_status           -- per invoice: held | released

ap.users                     -- id, email, role, password_hash
ap.agent_profile             -- name, owner_user_id, autonomy_level, updated_at
ap.invoice_files             -- id, sha256, filename, storage_path, uploaded_by
ap.cases                     -- id, invoice_file_id, status, autonomy_level_at_run,
                             -- policy_version_hash, decision, grand_total, vendor_id,
                             -- created_at, closed_at
ap.extracted_invoices        -- case_id, JSONB of ExtractedInvoice
ap.match_results             -- case_id, JSONB of MatchResult
ap.exceptions                -- case_id, code, severity, line_no, details JSONB
ap.invoice_line_allocations  -- invoice line ↔ po line ↔ grn line, qty
ap.writeups                  -- case_id, summary, email_draft
ap.human_actions             -- case_id, user_id, action, comment, edits JSONB
ap.agent_memory              -- §11
ap.llm_calls                 -- case_id, agent, provider, model, tokens_in/out,
                             -- latency_ms, cost_estimate (no prompt bodies)

audit.audit_event            -- id, ts, case_id, actor, event_type, payload JSONB,
                             -- prev_hash, hash
```

Case status machine:
`received → extracting → matching → deciding → awaiting_approval →
(approved → posted) | rejected | observed | failed`

Audit hash chain: `hash = sha256(prev_hash || canonical_json(event_without_hash))`.
Provide `GET /audit/verify` that recomputes the chain and reports the first break.
A Postgres trigger raises on UPDATE/DELETE of `audit.audit_event`.

Store uploaded PDFs on a local volume (`/data/invoices`) keyed by sha256. Uploading
the same file twice links to the same file and is flagged.

---

## 13. Backend API (FastAPI)

All endpoints under `/api`. JSON. Auth by session cookie (HTTP-only) from
`/api/auth/login`. Roles enforced server-side on every route.

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/auth/login` | any | Email + password → session |
| POST | `/auth/logout` | any | |
| GET | `/me` | any | Current user + role |
| GET | `/agent` | any | Agent profile: name, owner, autonomy level |
| PUT | `/agent/autonomy` | owner | `{level, reason}` → audited |
| POST | `/invoices` | clerk, owner | Multipart PDF upload → creates case, starts graph in background |
| POST | `/invoices/batch` | clerk, owner | Up to 50 PDFs |
| GET | `/cases` | any | Filters: status, severity, vendor, date range; pagination |
| GET | `/cases/{id}` | any | Full case: extracted, match, exceptions, decision, writeup, memory applied, timeline |
| GET | `/cases/{id}/events` | any | **SSE** stream of agent steps for live UI |
| GET | `/cases/{id}/file` | any | The PDF |
| POST | `/cases/{id}/actions` | clerk, owner | `{action: approve|reject|edit, comment, edits?}` → resumes graph |
| GET | `/memory` | any | List with status filter |
| POST | `/memory/{id}/accept` | owner | |
| POST | `/memory/{id}/revoke` | owner | |
| GET | `/audit` | any | Filter by case, actor, type |
| GET | `/audit/verify` | auditor, owner | Chain integrity check |
| GET | `/policy` | any | Current policy + hash |
| GET | `/metrics/summary` | any | Dashboard KPIs |
| GET | `/evals/latest` | any | Latest eval report JSON |
| GET | `/health` | public | DB + LLM provider status |

Errors: RFC 7807 problem+json. Request IDs on every log line.

Rate-limit upload and login endpoints (`slowapi`).

---

## 14. Frontend (Next.js)

Next.js 16 App Router, TypeScript strict, Tailwind, shadcn/ui, TanStack Query,
`react-pdf` for the invoice viewer. All calls go to the FastAPI backend; **no LLM
keys or provider calls in the frontend.** No `NEXT_PUBLIC_` secrets.

### 14.1 Pages
| Route | Content |
|---|---|
| `/login` | Email/password; demo users listed in a hint when `DEMO_MODE=true` |
| `/` | Dashboard: cases today, auto-posted %, exceptions by type (bar), value on hold (₹), median time-to-decision, agent card (name, owner, level) |
| `/upload` | Drag-and-drop PDFs; each becomes a row with a live status chip via SSE |
| `/inbox` | Approval queue: cases `awaiting_approval`, sorted by severity then amount. Shows why each is waiting |
| `/cases/[id]` | **Three-panel case view** (§14.2) |
| `/cases` | All cases, filterable table |
| `/settings/autonomy` | Level selector L0–L4 (L4 disabled with reason), required reason text, history of changes |
| `/memory` | Proposed / active / revoked / expired memories; accept or revoke (owner) |
| `/audit` | Event log, filter by case/actor/type; "Verify chain" button |
| `/evals` | Latest eval report: metrics table, confusion matrix per exception type, run date, model |

### 14.2 Case view layout
- **Left:** PDF viewer with highlighted regions for extracted fields (bounding
  boxes from pdfplumber when available).
- **Centre:** Match table — one row per invoice line with columns:
  PO qty / GRN accepted / Invoiced / PO price / Invoice price / GST PO / GST inv /
  status. Cells with variances are colour-coded by severity. Exceptions listed
  below with plain-language explanation from Writer.
- **Right:** Agent timeline (Intake → Matcher → Policy → Writer → Executor), each
  step expandable to show inputs/outputs summary, duration and model used; applied
  memory; decision with policy rule cited; vendor email draft (editable, copy
  button — never auto-sent); action bar: Approve / Reject / Edit match.
- Disabled buttons show *why* (e.g. "Clerks cannot approve critical exceptions").

### 14.3 UX rules
- Every number in ₹ formatted Indian style (`1,23,456.00`).
- Loading, empty and error states for every page.
- Works at 1280px wide and is usable at mobile width (inbox + case view stacked).
- Light and dark theme.

---

## 15. LLM layer

### 15.1 Providers
Selected by `LLM_PROVIDER`:

| Value | Model env var | Default model |
|---|---|---|
| `mock` (default) | — | deterministic, offline |
| `anthropic` | `ANTHROPIC_MODEL` | `claude-sonnet-5-5` |
| `gemini` | `GEMINI_MODEL` | provider's current flash model |
| `groq` | `GROQ_MODEL` | an available Llama model |
| `ollama` | `OLLAMA_MODEL` | `llama3.1:8b` (local) |

Use LangChain `init_chat_model` behind `app/llm/gateway.py`. Use structured output
(Pydantic schema) for every call. Retries: 2 with exponential backoff; on final
failure the case goes to `human_review` with `EXTRACTION_UNCERTAIN` or a writer
fallback template — it never crashes the graph.

### 15.2 Prompts
Store prompts as versioned files in `app/llm/prompts/*.md`. Each prompt has a
version header; the version is logged on `ap.llm_calls`. Prompts:
- `extract_invoice.md` — text → `ExtractedInvoice` (fields + confidence)
- `disambiguate_line.md` — invoice line + ≤5 candidates → choice
- `write_case_summary.md` — match result + decision → summary + per-exception text
- `write_vendor_email.md` — exceptions → polite, specific email draft

### 15.3 Mock mode
- Extraction: a deterministic rule-based parser that understands the synthetic
  invoice templates (regex on known layouts). Confidence 0.99 on known templates.
- Disambiguation: picks the highest rapidfuzz score.
- Writer: Jinja2 templates filled from the match result.
- Mock mode must make the full demo and the CI eval run with zero network access.

### 15.4 Cost and usage
Log tokens and latency for every call in `ap.llm_calls`. Show cost-per-invoice in
the eval report.

---

## 16. Synthetic data and evaluation

### 16.1 Generator (`scripts/generate_data.py`)
- Seeded (`--seed 42`) and reproducible.
- 25 vendors across ≥ 6 Indian states (valid GSTINs with correct checksum), 120
  POs, matching GRNs (some partial), and invoice PDFs.
- PDFs via `reportlab` in **4 different layouts** (different column orders, header
  positions, some with item codes, some without, some with PO reference, some
  without). 60% include an e-invoice QR signed with the test key.
- Realistic auto-parts items (bolts, bearings, gaskets, brake pads, wiring
  harness, castings) with HSN codes and GST rates.
- Each invoice has a **ground-truth sidecar** `*.truth.json`: expected extracted
  fields, expected exceptions, expected decision per autonomy level.

### 16.2 Scenario mix (golden set: 100 invoices)
| Scenario | Count |
|---|---|
| Clean match | 35 |
| Price variance within tolerance | 8 |
| Price variance above tolerance | 6 |
| Quantity over-billed | 6 |
| Partial delivery (clean) | 6 |
| Rejected goods billed | 4 |
| Tax rate mismatch | 5 |
| Tax split error (CGST/SGST vs IGST) | 5 |
| Arithmetic error | 4 |
| Duplicate invoice | 5 |
| Bank detail change | 4 |
| Vendor GSTIN mismatch | 3 |
| Missing PO | 3 |
| Missing PO reference (but matchable) | 4 |
| Amount above cap | 2 |

Golden set committed under `data/golden/`. A larger random set can be generated
on demand and is git-ignored.

### 16.3 Metrics (`scripts/run_eval.py` → `docs/EVAL.md` + `data/eval/latest.json`)
- Extraction: field-level accuracy per field; invoice-level exact-match rate.
- Exception detection: precision, recall, F1 per exception code; confusion matrix.
- Decision accuracy per autonomy level.
- **False auto-approval rate** (cases auto-posted that ground truth says need a
  human). Target **0** overall; CI fails if > 0 in mock mode.
- Critical-exception recall. Target **100%**; CI fails if lower.
- Median latency and cost per invoice (real-LLM runs only).
- Report header: date, git SHA, provider, model, prompt versions, policy hash.

`make eval` runs mock mode (CI). `make eval-live` runs the configured real
provider (manual, never in CI on forks).

### 16.4 Tests
- Unit: GSTIN checksum, GST math, normalisation, every exception rule, policy
  table (every exception × level), PII masking, audit hash chain, idempotent
  posting.
- Property-based (`hypothesis`): money math never uses float, totals reconcile.
- Integration: full graph in mock mode for one invoice of each scenario.
- Integration: interrupt → API restart → resume completes the case.
- Integration: role checks on `/cases/{id}/actions`.
- Security: audit UPDATE/DELETE raises; prompt never contains raw PII.
- Frontend: Playwright smoke test — login, upload, approve from inbox.
- Coverage target: ≥ 85% on `app/domain` and `app/agents`.

---

## 17. Milestones (build in this order)

Each milestone: code + tests + docs update. Do not skip ahead.

### M0 — Skeleton (day 1–2)
- Monorepo layout (§19), `uv` Python project, Next.js app, Docker Compose
  (postgres, api, web, langfuse optional profile), Makefile, pre-commit
  (ruff, mypy, gitleaks), GitHub Actions CI.
- **Accept:** `docker compose up` shows web at :3000 and `/api/health` OK;
  CI green.

### M1 — Domain + mock ERP + data generator
- SQLAlchemy models, Alembic migrations, seed command, GSTIN/GST utilities,
  synthetic generator with PDFs, QR and truth sidecars, golden set committed.
- **Accept:** `make seed` loads ERP; `make data` regenerates identical golden set
  from seed; GST/GSTIN unit tests pass.

### M2 — Deterministic core
- PDF text extraction (pdfplumber), QR decode + JWT verify, mock extractor,
  matcher (without LLM disambiguation), all exception rules, policy engine.
- **Accept:** a script processes the golden set with **no LLM** and reports
  exception precision/recall; all §7 rules unit-tested; policy table tested.

### M3 — LangGraph pipeline + audit
- Five agents as nodes, `CaseState`, conditional routing, Postgres checkpointer,
  `interrupt()` human review, executor with idempotent posting, audit hash chain
  with DB trigger.
- **Accept:** full graph runs in mock mode for all scenarios; restart-and-resume
  test passes; audit verify passes; duplicate posting impossible.

### M4 — LLM gateway + PII guard
- Gateway, providers, prompts, structured outputs, retries, usage logging,
  Presidio masking, LLM disambiguation in matcher, Writer with LLM.
- **Accept:** PII test passes; with `LLM_PROVIDER=anthropic` and a key, a golden
  invoice processes end to end; with no key, mock mode still passes everything.

### M5 — API
- All §13 endpoints, auth, roles, SSE, rate limits, problem+json errors.
- **Accept:** OpenAPI docs at `/api/docs`; role tests pass; SSE streams steps.

### M6 — Frontend
- All §14 pages, case view, inbox, autonomy settings, memory, audit, evals.
- **Accept:** Playwright smoke passes; full demo flow works in the browser in
  mock mode.

### M7 — Governed memory
- Proposal on human edit, owner accept/revoke, expiry, application in Intake and
  Matcher, display in case view.
- **Accept:** test — correcting a line alias once makes the next invoice from that
  vendor auto-match; revoking it stops that.

### M8 — Evaluation + docs + demo
- `run_eval.py`, `docs/EVAL.md` with real numbers (mock + one real provider),
  README, `docs/ARCHITECTURE.md` with diagrams, `docs/DECISIONS.md`, demo video.
- **Accept:** CI eval gates (false auto-approval = 0, critical recall = 100%) pass;
  README quick start works on a fresh clone.

---

## 18. Stretch goals (only after M8)
- OCR for scanned invoices (`docling` or Tesseract) with lower confidence → more
  human review.
- Email intake: poll an IMAP inbox for invoice attachments.
- Slack/Teams approval buttons (the stack slide mentions Teams and Slack).
- Vendor statement reconciliation agent (second agent sharing the same platform).
- Hosted demo behind a passcode with a spend-limited key.

---

## 19. Repository layout

```
three-way-match/
├── README.md
├── SPEC.md                      # this file
├── CLAUDE.md / AGENTS.md        # short coding-agent rules pointing to SPEC.md
├── LICENSE                      # MIT
├── .env.example
├── .gitignore
├── .pre-commit-config.yaml
├── Makefile
├── docker-compose.yml
├── policy/
│   └── ap_policy.yaml
├── api/                         # Python backend
│   ├── pyproject.toml
│   ├── alembic/
│   ├── app/
│   │   ├── main.py              # FastAPI app
│   │   ├── config.py            # pydantic-settings
│   │   ├── db/                  # engine, session, models
│   │   ├── domain/              # pure logic: gst.py, gstin.py, money.py,
│   │   │                        # matching.py, exceptions.py, policy.py
│   │   ├── erp/                 # ErpRepository interface + mock implementation
│   │   ├── ingest/              # pdf_text.py, qr.py, einvoice_jwt.py
│   │   ├── agents/              # intake.py, matcher.py, policy_agent.py,
│   │   │                        # writer.py, executor.py, graph.py, state.py
│   │   ├── llm/                 # gateway.py, providers.py, mock.py, prompts/
│   │   ├── pii/                 # recognizers.py, guard.py
│   │   ├── memory/              # service.py
│   │   ├── audit/               # log.py, verify.py
│   │   ├── api/                 # routers per resource, auth, deps
│   │   └── schemas/             # Pydantic models shared by API and agents
│   └── tests/
│       ├── unit/
│       ├── integration/
│       └── fixtures/
├── web/                         # Next.js frontend
│   ├── package.json
│   ├── app/                     # routes per §14.1
│   ├── components/
│   ├── lib/                     # api client, formatters (₹)
│   └── tests/                   # Playwright
├── scripts/
│   ├── generate_data.py
│   ├── seed.py
│   └── run_eval.py
├── data/
│   ├── golden/                  # committed PDFs + truth JSON
│   ├── keys/test_einvoice_public.pem
│   └── eval/latest.json
└── docs/
    ├── ARCHITECTURE.md
    ├── DECISIONS.md
    ├── EVAL.md
    └── OPEN_QUESTIONS.md
```

---

## 20. Tech stack

| Layer | Choice |
|---|---|
| Language (backend) | Python 3.12, managed with `uv` |
| Agents | LangGraph (latest stable 1.x, pinned in lockfile), `langgraph-checkpoint-postgres` |
| LLM access | LangChain `init_chat_model`; default real model `claude-sonnet-5-5`; mock default |
| Schemas | Pydantic v2, pydantic-settings |
| API | FastAPI, Uvicorn, SSE (`sse-starlette`), `slowapi` |
| DB | Postgres 16, SQLAlchemy 2.x, Alembic, psycopg 3 |
| PDF | pdfplumber; QR via `pyzbar` (or `zxing-cpp`) after rendering with `pypdfium2`; PyJWT for e-invoice |
| Matching | rapidfuzz, `decimal.Decimal` |
| PII | Microsoft Presidio + custom recognisers |
| Templates | Jinja2 (mock writer, emails) |
| Data gen | Faker (`en_IN`), reportlab, qrcode |
| Testing | pytest, hypothesis, pytest-asyncio, coverage; Playwright (web) |
| Quality | ruff, mypy (strict on `domain`, `agents`), gitleaks, pre-commit |
| Tracing | Langfuse (self-hosted, optional compose profile) |
| Frontend | Next.js 16 App Router, TypeScript strict, Tailwind, shadcn/ui, TanStack Query, react-pdf, Recharts |
| Infra | Docker Compose, GitHub Actions |

---

## 21. Configuration (`.env.example`)

```bash
# ---- LLM (mock needs no key) ----
LLM_PROVIDER=mock                 # mock | anthropic | gemini | groq | ollama
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=claude-sonnet-5-5
GEMINI_API_KEY=
GEMINI_MODEL=
GROQ_API_KEY=
GROQ_MODEL=
OLLAMA_BASE_URL=http://host.docker.internal:11434
OLLAMA_MODEL=llama3.1:8b

# ---- Database ----
DATABASE_URL=postgresql+psycopg://twm:twm@db:5432/twm

# ---- App ----
SESSION_SECRET=change-me
DEMO_MODE=true
DEMO_PASSWORD=change-me
POLICY_PATH=/app/policy/ap_policy.yaml
INVOICE_STORAGE_PATH=/data/invoices
EINVOICE_PUBLIC_KEY_PATH=/app/data/keys/test_einvoice_public.pem

# ---- Tracing (optional) ----
LANGFUSE_HOST=
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=

# ---- Web ----
API_BASE_URL=http://api:8000
```

`.gitignore` must include `.env`, `.env.*` (except `.env.example`), generated
data outside `data/golden/`, and any private keys.

---

## 22. Makefile targets

```
make up          # docker compose up --build
make down
make seed        # load mock ERP from golden set
make data        # regenerate golden set (seeded)
make test        # backend unit + integration (mock mode)
make test-web    # Playwright
make lint        # ruff + mypy + eslint + tsc
make eval        # mock-mode eval, writes docs/EVAL.md
make eval-live   # real provider eval (manual)
make audit-verify
```

---

## 23. CI (GitHub Actions)

On every push and PR:
1. Backend: `uv sync`, ruff, mypy, pytest with a Postgres service container.
2. Frontend: install, eslint, `tsc --noEmit`, build.
3. Eval: `make eval` in mock mode; fail if false auto-approval > 0 or critical
   recall < 100%.
4. gitleaks scan.

Real-LLM tests run only on manual dispatch (`workflow_dispatch`) using repository
secrets, never on pull requests from forks.

---

## 24. Security checklist
- [ ] No secrets in code or history (gitleaks in pre-commit and CI; GitHub push
      protection enabled).
- [ ] API keys only on the backend; none in Next.js public env.
- [ ] Passwords hashed with argon2; HTTP-only, SameSite=Lax session cookies.
- [ ] Server-side role checks on every mutating route.
- [ ] File upload: PDF MIME + magic-byte check, size limit 10 MB, stored by hash,
      never executed.
- [ ] PII masked before every LLM call; prompt bodies never logged.
- [ ] Audit log append-only with hash chain.
- [ ] Rate limits on login and upload.

---

## 25. README outline (for the final repo)
1. One-line pitch + 2–3 min demo video + screenshot of case view.
2. The problem (three-way match in 5 lines).
3. **Quick start** — `git clone`, `docker compose up`, open `localhost:3000`, log in
   as `owner@demo.local`. No key needed.
4. Run with a real LLM — copy `.env.example`, set `LLM_PROVIDER` and key.
5. How it works — DAOX table of the five agents, graph diagram.
6. Autonomy levels and governance (owner, audit, memory, PII).
7. Evaluation results (table from `docs/EVAL.md`).
8. Design decisions (link).
9. Tech stack.
10. Roadmap.

---

## 26. Coding conventions for the agent
- Keep `app/domain` pure: no DB, no network, no LLM. Everything there is
  unit-testable with plain inputs.
- Money: `Decimal` only, quantised to `0.01` with `ROUND_HALF_UP`. A lint rule or
  test must catch `float` in `domain/`.
- Every agent node: typed input/output, one audit event in, one out, no hidden
  side effects outside the Executor.
- Only `app/llm/gateway.py` talks to providers.
- Only `app/agents/executor.py` writes to `erp.ap_ledger_entries` and
  `erp.payment_status`.
- Small functions, explicit names, docstrings on public functions, no dead code.
- Commit per logical change with Conventional Commit messages.
- Update `docs/DECISIONS.md` whenever a non-obvious choice is made.
