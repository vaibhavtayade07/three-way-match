# Three-Way Match Agent

**A governed team of AI agents that checks supplier invoices against purchase orders and goods
receipts before anyone gets paid — with a named human owner, an autonomy dial, an append-only
audit trail, PII masking, governed memory and a measured evaluation suite.**

## Demo video

https://github.com/user-attachments/assets/98158cc5-ea99-47cc-9ea7-077b15ed8a5c

30-second demo. Full-quality file: [`docs/demo.mp4`](docs/demo.mp4).

![Case view](docs/case-view.png)

## The problem

Before an Indian manufacturer pays a supplier, accounts payable checks that three documents
agree: the **purchase order** (what we ordered, at what price), the **goods receipt note** (what
actually arrived and was accepted) and the **supplier invoice** (what we're being charged).
Mismatches are routine — wrong price, billed for more than received, wrong GST, duplicates,
arithmetic slips — and some are fraud signals, like changed bank details. Today a clerk does
this by hand in spreadsheets.

Here, agents do the reading, matching, policy checks, write-up and posting. A human owner
decides how much they may do alone, approves exceptions and answers for the outcome.

## Quick start (no API key needed)

```bash
git clone https://github.com/vaibhavtayade07/three-way-match.git && cd three-way-match
docker compose up --build
```

Open <http://localhost:3000> and sign in as `owner@demo.local` with password `change-me`
(set `DEMO_PASSWORD` in `.env` to change it). Upload invoices from
`data/golden/invoices/` on the **Upload** page and watch the agents work.

Other demo users: `clerk@demo.local` (AP clerk) and `auditor@demo.local` (read-only).
API docs: <http://localhost:8000/api/docs>.

Everything runs in **mock mode** by default: deterministic extraction and Jinja2 write-ups, no
network calls.

> **Windows tip:** if pages feel slow at `localhost`, open <http://127.0.0.1:3000> instead.
> Docker publishes ports on IPv4 only, and Windows tries IPv6 (`::1`) first for `localhost`,
> which adds a delay to new connections.

## Run with a real LLM

```bash
cp .env.example .env
# set LLM_PROVIDER=anthropic and ANTHROPIC_API_KEY=...   (or gemini / groq / ollama)
docker compose up --build
```

The default real model is `claude-sonnet-5-5`. Every call goes through one gateway
(`api/app/llm/gateway.py`) that masks PII first, uses versioned prompts, retries twice, records
tokens/latency/cost (never prompt bodies) and falls back to a human review or a template
write-up if the provider fails.

## How it works

| Agent | DAOX | Uses an LLM? | Responsibility |
|---|---|---|---|
| **Intake** | Data | Extraction only, on masked text | PDF text, e-invoice QR + signature check, bank details by regex, extraction, deterministic re-validation, ERP lookup |
| **Matcher** | Analysis | Only to choose among ≤ 5 ambiguous PO lines (re-verified) | Match invoice ↔ PO ↔ GRN lines, allocate quantities, raise every exception |
| **Policy** | Analysis | No | Pure function of match result + versioned policy + autonomy level |
| **Writer** | Output | Yes | Case summary, plain-language explanations, vendor email draft (never sent) |
| **Executor** | eXecution | No | Re-checks policy and approver, posts idempotently, releases payment |

```
intake ─► matcher ─► policy ─► writer ─┬─► executor ─► record     (auto, within autonomy)
   │                                   ├─► record                 (L0: observe only)
   └──(unreadable)──► writer           └─► human_review ──approve──► executor
                                              │  reject ──► record
                                              └─ edit ────► matcher (re-run)
```

Routing is an explicit LangGraph `StateGraph`, not an LLM supervisor (why: `docs/DECISIONS.md`
D-001). Waiting cases live in the Postgres checkpointer and survive restarts.

**The LLM never decides an amount, a quantity, a tax value or a match result.** All money math
is `decimal.Decimal`; floats are rejected by a static test. LLM outputs return numbers as
strings and every one is re-validated against the document text and recomputed.

## Governance

- **Autonomy dial.** L0 observe · L1 suggest · L2 act on clean matches and notify · L3 act within
  policy tolerance · L4 shown but disabled ("requires 90 days at L3 with zero overturned
  decisions"). Every change needs a reason and is audited.
- **Critical exceptions always wait for the owner**, at every level: duplicates, bank-detail
  changes, vendor mismatches, missing PO, unreadable documents, amounts above the hard cap.
- **Roles.** Clerks approve below ₹2,00,000 and never critical cases; the owner approves anything;
  auditors read. Disabled buttons say why.
- **Audit.** Every agent step, human action, autonomy change, memory change and posting is an
  event in a hash-chained table that a database trigger makes append-only. `Verify chain`
  recomputes it.
- **PII.** Bank accounts, IFSC, PAN, phones, emails and contact names are masked with stable
  placeholders before any LLM call (Presidio + custom recognisers). GSTIN is not PII here.
- **Governed memory.** When a reviewer corrects a match, the system *proposes* a memory (e.g.
  "this vendor's `XQ77 kit` is our `CRT-5PLY`"). It is used only after the owner accepts it,
  shows up on every case it influences ("Applied memory #12"), expires after 180 days and can
  only tighten tolerances, never loosen them.

## Evaluation

100-invoice golden set (15 scenarios, 4 PDF layouts, 60 % with signed e-invoice QR) with
ground-truth sidecars. From [`docs/EVAL.md`](docs/EVAL.md), mock mode:

| Metric | Result | Gate |
|---|---|---|
| False auto-approval rate | **0 %** (0 of 200 human-required decisions) | must be 0 |
| Critical-exception recall | **100 %** | must be 100 % |
| Exception precision / recall | 100 % / 100 % on all 13 codes present | — |
| Decision accuracy L0–L3 | 100 % | — |

Mock-mode extraction is a parser written for the synthetic layouts, so its 100 % extraction score
is not a claim about LLM extraction; `make eval-live` measures that with a real provider. CI
fails if either gate breaks.

## Development

Requires Python 3.12 + [uv](https://docs.astral.sh/uv/), Node 22, Docker.

```bash
docker compose up -d db      # Postgres on 127.0.0.1:5434
make seed                    # migrate + load mock ERP + demo users
make dev-api                 # FastAPI on :8000
make dev-web                 # Next.js on :3000
make test                    # 200+ backend tests (needs the db container)
make lint                    # ruff, mypy (strict on domain/agents), eslint, tsc
make eval                    # golden-set eval, writes docs/EVAL.md
make data                    # regenerate the golden set (seed 42, reproducible)
make test-web                # Playwright smoke: login → upload → approve from inbox
```

On Windows without `make`, run the commands inside the `Makefile` directly.

**Page speed:** `make dev-web` compiles each page the first time you open it (~0.4 s per page,
more on slower disks), then ~0.1 s. The production build (`docker compose up`, or
`cd web && npm run build && npm start`) switches pages in under 70 ms — use it for demos.

## Demo script

1. Sign in as the owner; dashboard shows the agent card (Matcha, owner, L1).
2. Upload `001_clean.pdf`, `044_price_above_tolerance.pdf`, `085_bank_detail_change.pdf`,
   `080_duplicate_invoice.pdf`; watch live status on the upload page.
3. Inbox: sorted by severity then amount, each showing why it waits.
4. Open the bank-change case: PDF with highlighted fields, match table, timeline, vendor email
   draft. Sign in as the clerk: Approve is disabled with "Clerks cannot approve critical
   exceptions".
5. Autonomy → L2 with a reason; upload another clean invoice; it posts itself.
6. Audit log → Verify chain. Evaluation page → gates.

## Documentation

- [`SPEC.md`](SPEC.md) — the build specification
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — diagrams and where each invariant lives
- [`docs/DECISIONS.md`](docs/DECISIONS.md) — design decisions
- [`docs/EVAL.md`](docs/EVAL.md) — measured results
- [`docs/OPEN_QUESTIONS.md`](docs/OPEN_QUESTIONS.md) — spec ambiguities and the choices made

## Tech stack

Python 3.12 · LangGraph 1.x + Postgres checkpointer · LangChain `init_chat_model` · FastAPI ·
SQLAlchemy 2 + Alembic · Postgres 16 · pdfplumber · pypdfium2 + zxing-cpp · PyJWT · rapidfuzz ·
Microsoft Presidio · Jinja2 · Next.js 16 · React 19 · TypeScript · Tailwind 4 · TanStack Query ·
react-pdf · Recharts · Playwright · Docker Compose · GitHub Actions.

## Roadmap

OCR for scanned invoices (lower confidence → more human review) · IMAP invoice intake ·
Slack/Teams approval buttons · vendor statement reconciliation agent · hosted demo with a
spend-limited key.

## License

MIT
