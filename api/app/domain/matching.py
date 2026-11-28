"""Deterministic three-way matching (SPEC §9.5) and line-level exception rules.

The only non-deterministic step, choosing among ambiguous candidates, is injected as a
``Disambiguator`` callable. Whatever it returns is re-verified here (HSN and UoM must
agree), so the LLM can never force a match on its own.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from rapidfuzz import fuzz

from app.domain import exceptions as rules
from app.domain.money import ZERO, q2
from app.schemas.models import (
    Allocation,
    ErpContext,
    ExceptionCode,
    ExceptionItem,
    ExtractedInvoice,
    Grn,
    InvoiceLine,
    LineMatch,
    LineOverride,
    MatchResult,
    MemoryRef,
    Policy,
    PoLine,
    PurchaseOrder,
)

MATCH_THRESHOLD = Decimal("90")
UNMATCHED_THRESHOLD = Decimal("60")
MAX_CANDIDATES = 5
HUNDRED = Decimal("100")


@dataclass(frozen=True)
class Candidate:
    """A PO line that an invoice line might correspond to."""

    po_number: str
    po_date_ord: int
    line: PoLine
    score: Decimal

    @property
    def key(self) -> str:
        return f"{self.po_number}#{self.line.line_no}"


@dataclass(frozen=True)
class Choice:
    """Disambiguator answer: a candidate key (``PO#line``) or None."""

    candidate_key: str | None
    confidence: Decimal
    reason: str


Disambiguator = Callable[[InvoiceLine, Sequence[Candidate]], Choice]


@dataclass
class _Ledger:
    """Tracks quantities allocated while processing one invoice."""

    used: dict[str, Decimal] = field(default_factory=dict)

    def taken(self, key: str) -> Decimal:
        return self.used.get(key, ZERO)

    def take(self, key: str, qty: Decimal) -> None:
        self.used[key] = self.taken(key) + qty


def normalize_text(text: str) -> str:
    """Lowercase, collapse punctuation and whitespace for fuzzy matching and aliases."""
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def highest_score_choice(line: InvoiceLine, candidates: Sequence[Candidate]) -> Choice:
    """Default disambiguator (mock mode): pick the highest-scoring candidate."""
    del line
    if not candidates:
        return Choice(None, ZERO, "no candidates")
    best = max(candidates, key=lambda c: c.score)
    return Choice(best.key, best.score / HUNDRED, "highest fuzzy score")


def score_candidate(line: InvoiceLine, po_line: PoLine) -> Decimal:
    """0–100 score: 80% description similarity + 10 for equal HSN + up to 10 for price proximity."""
    ratio = Decimal(
        str(
            round(
                fuzz.token_set_ratio(
                    normalize_text(line.description), normalize_text(po_line.description)
                ),
                2,
            )
        )
    )
    hsn_bonus = Decimal("10") if line.hsn_code == po_line.hsn_code else ZERO
    if po_line.unit_price > 0:
        pct = abs(line.unit_price - po_line.unit_price) / po_line.unit_price * HUNDRED
        proximity = max(ZERO, Decimal("1") - pct / Decimal("20")) * Decimal("10")
    else:
        proximity = ZERO
    return q2(ratio * Decimal("0.8") + hsn_bonus + proximity)


def candidate_pos(invoice: ExtractedInvoice, ctx: ErpContext) -> list[PurchaseOrder]:
    """Referenced PO if it exists; otherwise every open PO of the resolved vendor."""
    if invoice.po_reference:
        for po in ctx.purchase_orders:
            if po.po_number == invoice.po_reference:
                return [po]
    if ctx.vendor is None:
        return []
    return sorted(
        (
            po
            for po in ctx.purchase_orders
            if po.vendor_id == ctx.vendor.id and po.status != "closed"
        ),
        key=lambda po: po.po_date,
    )


def _alias_item_code(
    line: InvoiceLine, memory: Sequence[MemoryRef], vendor_id: str | None
) -> tuple[str, str] | None:
    """Return (item_code, memory_id) if an active description_alias memory applies."""
    wanted = normalize_text(line.description)
    for mem in memory:
        if mem.kind != "description_alias":
            continue
        if mem.scope == "vendor" and mem.vendor_id != vendor_id:
            continue
        if normalize_text(str(mem.content.get("alias", ""))) == wanted:
            return str(mem.content.get("item_code", "")), mem.id
    return None


def _grns_for(
    po_number: str, line_no: int, grns: Sequence[Grn]
) -> list[tuple[Grn, Decimal, Decimal]]:
    """(grn, accepted, rejected) for a PO line, oldest GRN first."""
    rows: list[tuple[Grn, Decimal, Decimal]] = []
    for grn in sorted((g for g in grns if g.po_number == po_number), key=lambda g: g.received_date):
        for gl in grn.lines:
            if gl.po_line_no == line_no:
                rows.append((grn, gl.qty_accepted, gl.qty_rejected))
    return rows


def _available(cand: Candidate, ctx: ErpContext, ledger: _Ledger) -> Decimal:
    accepted = sum((a for _, a, _ in _grns_for(cand.po_number, cand.line.line_no, ctx.grns)), ZERO)
    return accepted - ctx.already_invoiced.get(cand.key, ZERO) - ledger.taken(cand.key)


def _select(
    line: InvoiceLine,
    candidates: list[Candidate],
    ctx: ErpContext,
    ledger: _Ledger,
    memory: Sequence[MemoryRef],
    disambiguate: Disambiguator,
    override: LineOverride | None,
    applied: list[str],
) -> tuple[Candidate | None, str, str]:
    """Pick the PO line for an invoice line. Returns (candidate, method, reason)."""
    if override is not None:
        for c in candidates:
            if c.po_number == override.po_number and c.line.line_no == override.po_line_no:
                return c, "human", "matched by a human reviewer"
        return None, "none", "human override points to a PO line that is not a candidate"

    alias = _alias_item_code(line, memory, ctx.vendor.id if ctx.vendor else None)
    if alias is not None:
        code, mem_id = alias
        hits = [c for c in candidates if c.line.item_code == code]
        if hits:
            applied.append(mem_id)
            return (
                _prefer(hits, line, ctx, ledger),
                "memory",
                f"description alias from memory #{mem_id}",
            )

    if line.item_code:
        hits = [c for c in candidates if c.line.item_code == line.item_code]
        if hits:
            return _prefer(hits, line, ctx, ledger), "item_code", "exact item code"

    if not candidates:
        return None, "none", "no candidate PO lines"
    ranked = sorted(candidates, key=lambda c: c.score, reverse=True)
    best = ranked[0]
    if best.score >= MATCH_THRESHOLD:
        top = [c for c in ranked if c.score == best.score]
        return _prefer(top, line, ctx, ledger), "fuzzy", f"description score {best.score}"
    if best.score < UNMATCHED_THRESHOLD:
        return None, "none", f"best description score {best.score} is below {UNMATCHED_THRESHOLD}"

    shortlist = ranked[:MAX_CANDIDATES]
    choice = disambiguate(line, shortlist)
    chosen = next((c for c in shortlist if c.key == choice.candidate_key), None)
    if chosen is None:
        return None, "none", f"disambiguation found no match: {choice.reason}"
    if chosen.line.hsn_code != line.hsn_code or chosen.line.uom != line.uom:
        return None, "none", "disambiguated candidate rejected: HSN or UoM disagree"
    return chosen, "llm", f"disambiguated ({choice.reason})"


def _prefer(
    hits: list[Candidate], line: InvoiceLine, ctx: ErpContext, ledger: _Ledger
) -> Candidate:
    """Tie-break: enough received qty, then best score (price proximity), oldest PO, line no."""
    return sorted(
        hits,
        key=lambda c: (
            _available(c, ctx, ledger) < line.qty,
            -c.score,
            c.po_date_ord,
            c.line.line_no,
        ),
    )[0]


def match_invoice(
    invoice: ExtractedInvoice,
    ctx: ErpContext,
    policy: Policy,
    memory: Sequence[MemoryRef] = (),
    disambiguate: Disambiguator = highest_score_choice,
    overrides: Sequence[LineOverride] = (),
) -> MatchResult:
    """Match an extracted invoice against PO and GRN data and emit every §7 exception."""
    exceptions: list[ExceptionItem] = []
    applied: list[str] = []
    pos = candidate_pos(invoice, ctx)

    for header_rule in (
        rules.rule_extraction_uncertain(invoice),
        rules.rule_qr_text_mismatch(invoice),
        rules.rule_vendor_mismatch(invoice, ctx),
        rules.rule_bank_detail_change(invoice, ctx),
        rules.rule_duplicate(invoice, ctx, policy.duplicate_window_days),
        rules.rule_amount_above_cap(invoice, policy),
        rules.rule_arithmetic(invoice, policy.arithmetic_tolerance_abs),
        rules.rule_tax_split(invoice, pos),
    ):
        if header_rule is not None:
            exceptions.append(header_rule)

    tol_pct, tol_abs, tol_mem = _effective_price_tolerance(policy, memory, ctx)
    if tol_mem:
        applied.append(tol_mem)

    ledger = _Ledger()
    by_override = {o.invoice_line_no: o for o in overrides}
    line_matches: list[LineMatch] = []
    price_hits: list[tuple[LineMatch, Decimal, Decimal]] = []

    for line in invoice.lines:
        candidates = [
            Candidate(po.po_number, po.po_date.toordinal(), pl, score_candidate(line, pl))
            for po in pos
            for pl in po.lines
        ]
        chosen, method, reason = _select(
            line,
            candidates,
            ctx,
            ledger,
            memory,
            disambiguate,
            by_override.get(line.line_no),
            applied,
        )
        lm = LineMatch(
            invoice_line_no=line.line_no,
            description=line.description,
            invoiced_qty=line.qty,
            invoice_price=line.unit_price,
            invoice_gst_rate=line.gst_rate,
            method=method,
            reason=reason,
        )
        if chosen is None:
            lm.status = "unmatched"
            line_matches.append(lm)
            continue
        line_exc = _evaluate_line(line, chosen, ctx, ledger, lm)
        exceptions.extend(line_exc)
        if line.unit_price != chosen.line.unit_price:
            pct = abs(line.unit_price - chosen.line.unit_price) / chosen.line.unit_price * HUNDRED
            impact = q2(abs(line.unit_price - chosen.line.unit_price) * line.qty)
            price_hits.append((lm, q2(pct), impact))
        line_matches.append(lm)

    exceptions.extend(_price_exceptions(price_hits, tol_pct, tol_abs))

    unmatched = [lm for lm in line_matches if lm.status == "unmatched"]
    if line_matches and len(unmatched) == len(line_matches):
        exceptions.append(
            ExceptionItem(
                code=ExceptionCode.MISSING_PO,
                severity="critical",
                message="No purchase order could be found for this vendor and these lines.",
                details={
                    "po_reference": invoice.po_reference,
                    "candidate_pos": [po.po_number for po in pos],
                },
            )
        )
    else:
        for lm in unmatched:
            exceptions.append(
                ExceptionItem(
                    code=ExceptionCode.UNMATCHED_LINE,
                    severity="major",
                    line_no=lm.invoice_line_no,
                    message=f"Invoice line {lm.invoice_line_no} ('{lm.description}') matches no PO line.",
                    details={"reason": lm.reason or ""},
                )
            )

    _set_line_status(line_matches, exceptions)
    return MatchResult(
        vendor_id=ctx.vendor.id if ctx.vendor else None,
        po_numbers=sorted({lm.po_number for lm in line_matches if lm.po_number}),
        line_matches=line_matches,
        exceptions=exceptions,
        grand_total=invoice.grand_total,
        applied_memory_ids=list(dict.fromkeys(applied)),
    )


def _evaluate_line(
    line: InvoiceLine, cand: Candidate, ctx: ErpContext, ledger: _Ledger, lm: LineMatch
) -> list[ExceptionItem]:
    """Quantity, GRN and tax-rate checks for one matched line; fills ``lm`` in place."""
    out: list[ExceptionItem] = []
    pl = cand.line
    grn_rows = _grns_for(cand.po_number, pl.line_no, ctx.grns)
    accepted = sum((a for _, a, _ in grn_rows), ZERO)
    rejected = sum((r for _, _, r in grn_rows), ZERO)
    already = ctx.already_invoiced.get(cand.key, ZERO) + ledger.taken(cand.key)
    available = accepted - already

    lm.po_number, lm.po_line_no, lm.item_code = cand.po_number, pl.line_no, pl.item_code
    lm.score = cand.score
    lm.po_qty, lm.po_price, lm.po_gst_rate = pl.qty_ordered, pl.unit_price, pl.gst_rate
    lm.grn_accepted, lm.grn_rejected, lm.already_invoiced = accepted, rejected, already

    if line.gst_rate != pl.gst_rate:
        out.append(
            ExceptionItem(
                code=ExceptionCode.TAX_RATE_MISMATCH,
                severity="major",
                line_no=line.line_no,
                message=f"Line {line.line_no} charges GST {line.gst_rate}% but the PO says {pl.gst_rate}%.",
                details={"invoice_rate": str(line.gst_rate), "po_rate": str(pl.gst_rate)},
            )
        )

    if not grn_rows:
        out.append(
            ExceptionItem(
                code=ExceptionCode.MISSING_GRN,
                severity="major",
                line_no=line.line_no,
                message=f"PO {cand.po_number} line {pl.line_no} has no goods receipt yet.",
                details={"po_number": cand.po_number, "po_line_no": pl.line_no},
            )
        )
        return out

    if line.qty > available:
        if rejected > 0 and line.qty <= available + rejected:
            out.append(
                ExceptionItem(
                    code=ExceptionCode.REJECTED_GOODS_BILLED,
                    severity="major",
                    line_no=line.line_no,
                    message=f"Line {line.line_no} bills {line.qty} but only {available} were accepted; "
                    f"{rejected} were rejected at receipt.",
                    details={
                        "invoiced": str(line.qty),
                        "available": str(available),
                        "rejected": str(rejected),
                    },
                )
            )
        else:
            out.append(
                ExceptionItem(
                    code=ExceptionCode.QTY_OVER_BILLED,
                    severity="major",
                    line_no=line.line_no,
                    message=f"Line {line.line_no} bills {line.qty} but only {available} are accepted "
                    "and not yet invoiced.",
                    details={
                        "invoiced": str(line.qty),
                        "available": str(available),
                        "accepted": str(accepted),
                        "already_invoiced": str(already),
                    },
                )
            )
    elif accepted < pl.qty_ordered:
        out.append(
            ExceptionItem(
                code=ExceptionCode.PARTIAL_DELIVERY,
                severity="info",
                line_no=line.line_no,
                message=f"Partial delivery: {accepted} of {pl.qty_ordered} received; invoice matches "
                "what was received.",
                details={"accepted": str(accepted), "ordered": str(pl.qty_ordered)},
            )
        )

    to_allocate = min(line.qty, max(available, ZERO))
    skip = already
    for grn, acc, _ in grn_rows:
        usable = acc
        if skip > 0:
            consumed = min(skip, usable)
            usable -= consumed
            skip -= consumed
        take = min(usable, to_allocate)
        if take > 0:
            lm.allocations.append(
                Allocation(
                    po_number=cand.po_number,
                    po_line_no=pl.line_no,
                    grn_number=grn.grn_number,
                    qty=take,
                )
            )
            to_allocate -= take
    ledger.take(cand.key, line.qty)
    return out


def _effective_price_tolerance(
    policy: Policy, memory: Sequence[MemoryRef], ctx: ErpContext
) -> tuple[Decimal, Decimal, str | None]:
    """Policy tolerance, tightened (never loosened) by an applicable tolerance_hint memory."""
    pct, absolute, used = policy.price_tolerance_pct, policy.price_tolerance_abs, None
    vendor_id = ctx.vendor.id if ctx.vendor else None
    for mem in memory:
        if mem.kind != "tolerance_hint":
            continue
        if mem.scope == "vendor" and mem.vendor_id != vendor_id:
            continue
        hint_pct = mem.content.get("price_tolerance_pct")
        hint_abs = mem.content.get("price_tolerance_abs")
        if hint_pct is not None and Decimal(str(hint_pct)) < pct:
            pct, used = Decimal(str(hint_pct)), mem.id
        if hint_abs is not None and Decimal(str(hint_abs)) < absolute:
            absolute, used = Decimal(str(hint_abs)), mem.id
    return pct, absolute, used


def _price_exceptions(
    hits: list[tuple[LineMatch, Decimal, Decimal]], tol_pct: Decimal, tol_abs: Decimal
) -> list[ExceptionItem]:
    """PRICE_VARIANCE per line; minor only if every line is within pct and total impact ≤ abs."""
    if not hits:
        return []
    total_impact = sum((impact for _, _, impact in hits), ZERO)
    within = all(pct <= tol_pct for _, pct, _ in hits) and total_impact <= tol_abs
    severity = "minor" if within else "major"
    return [
        ExceptionItem(
            code=ExceptionCode.PRICE_VARIANCE,
            severity=severity,
            line_no=lm.invoice_line_no,
            message=f"Line {lm.invoice_line_no} price ₹{lm.invoice_price} vs PO ₹{lm.po_price} "
            f"({pct}%, impact ₹{impact}); tolerance {tol_pct}% / ₹{tol_abs} per invoice.",
            details={
                "pct": str(pct),
                "impact": str(impact),
                "total_impact": str(total_impact),
                "tolerance_pct": str(tol_pct),
                "tolerance_abs": str(tol_abs),
            },
        )
        for lm, pct, impact in hits
    ]


def _set_line_status(line_matches: list[LineMatch], exceptions: list[ExceptionItem]) -> None:
    for lm in line_matches:
        if lm.status == "unmatched":
            continue
        mine = [e for e in exceptions if e.line_no == lm.invoice_line_no]
        worst = rules.worst_severity(mine)
        lm.status = worst if worst else "ok"  # type: ignore[assignment]
