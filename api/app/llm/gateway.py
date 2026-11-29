"""The only path to an LLM (SPEC §10, §15).

Every call: mask PII in all inputs → render a versioned prompt → call the provider with
retries → record tokens/latency/cost (never prompt bodies) → return a typed result.
Callers get deterministic fallbacks on failure; the graph never crashes because of an LLM.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel

from app.config import Settings, get_settings
from app.domain.matching import Candidate, Choice
from app.domain.money import format_inr, to_decimal
from app.llm import providers
from app.llm.mock import MockProvider
from app.llm.prompts import load_prompt
from app.llm.schemas import CaseSummaryOut, DisambiguationOut, LlmExtraction, VendorEmailOut
from app.pii.guard import PiiGuard, PiiSession
from app.schemas.models import (
    Decision,
    ExtractedInvoice,
    FieldMeta,
    InvoiceLine,
    MatchResult,
    Writeup,
)

log = logging.getLogger(__name__)
UsageSink = Callable[[dict[str, Any]], None]

# USD per million tokens (input, output). Override or extend with env if prices change.
PRICES_PER_MTOK: dict[str, tuple[Decimal, Decimal]] = {
    "claude-sonnet-5-5": (Decimal("2.00"), Decimal("10.00")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-opus-5-5": (Decimal("4.00"), Decimal("20.00")),
}
MAX_RETRIES = 2


def _backoff_seconds(exc: Exception, attempt: int) -> float:
    """Short exponential backoff; rate limits wait for the provider's retry-after (max 30 s)."""
    if "RateLimit" in type(exc).__name__:
        headers = getattr(getattr(exc, "response", None), "headers", None) or {}
        try:
            return float(min(30.0, float(headers.get("retry-after", "")) + 0.5))
        except ValueError:
            return float(min(30.0, 5.0 * (2**attempt)))
    return 0.5 * float(2**attempt)


class LlmError(RuntimeError):
    """Raised after retries are exhausted."""


@dataclass
class _Stats:
    calls: int = 0
    failures: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost: Decimal = Decimal("0")
    extraction_calls: int = 0
    latencies_ms: list[int] = field(default_factory=list)


def _mask_tree(value: Any, session: PiiSession) -> Any:
    if isinstance(value, str):
        return session.mask(value)
    if isinstance(value, dict):
        return {k: _mask_tree(v, session) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_tree(v, session) for v in value]
    return value


class LlmGateway:
    def __init__(
        self,
        provider: str,
        settings: Settings,
        usage_sink: UsageSink | None = None,
        guard: PiiGuard | None = None,
    ) -> None:
        self.provider = provider
        self.settings = settings
        self.usage_sink = usage_sink
        self.guard = guard or PiiGuard.create(settings.pii_use_ner)
        self.stats = _Stats()
        self._mock = MockProvider() if provider == "mock" else None
        self._chat: Any = None
        self.model = (
            MockProvider.model if provider == "mock" else providers.model_name(settings, provider)
        )

    @classmethod
    def from_settings(
        cls, provider_override: str | None = None, usage_sink: UsageSink | None = None
    ) -> LlmGateway:
        settings = get_settings()
        return cls(provider_override or settings.llm_provider, settings, usage_sink)

    @property
    def mock(self) -> MockProvider | None:
        return self._mock

    # ------------------------------------------------------------------ core
    def llm_call(
        self,
        *,
        agent: str,
        prompt_name: str,
        variables: dict[str, Any],
        schema: type[BaseModel],
        case_id: str | None,
        session: PiiSession | None = None,
    ) -> BaseModel:
        """Mask → render → call (with retries) → log usage → typed output."""
        session = session or self.guard.session()
        masked = _mask_tree(variables, session)
        prompt = load_prompt(prompt_name)
        rendered = prompt.render(**masked)
        last_exc: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            started = time.perf_counter()
            try:
                result, tin, tout = self._invoke(prompt_name, rendered, masked, schema)
                self._record(agent, prompt_name, prompt.version, case_id, tin, tout, started, True)
                return result
            except Exception as exc:
                last_exc = exc
                self._record(agent, prompt_name, prompt.version, case_id, 0, 0, started, False)
                log.warning(
                    "llm call %s failed (attempt %d): %s",
                    prompt_name,
                    attempt + 1,
                    type(exc).__name__,
                )
                if attempt < MAX_RETRIES:
                    time.sleep(_backoff_seconds(exc, attempt))
        raise LlmError(f"{prompt_name} failed after {MAX_RETRIES + 1} attempts") from last_exc

    def _invoke(
        self, prompt_name: str, rendered: str, masked: dict[str, Any], schema: type[BaseModel]
    ) -> tuple[BaseModel, int, int]:
        if self._mock is not None:
            result = self._mock.invoke(prompt_name, rendered, masked, schema)
            return result, len(rendered) // 4, len(result.model_dump_json()) // 4
        if self._chat is None:
            self._chat = providers.build_chat_model(self.settings, self.provider)
        runnable = providers.structured(self._chat, self.provider, schema)
        callbacks = providers.tracing_callbacks(self.settings)
        out = runnable.invoke(rendered, config={"callbacks": callbacks} if callbacks else None)
        parsed = out.get("parsed")
        if parsed is None:
            raise ValueError(f"structured output parsing failed: {out.get('parsing_error')}")
        usage = getattr(out.get("raw"), "usage_metadata", None) or {}
        return parsed, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))

    def _record(
        self,
        agent: str,
        prompt_name: str,
        version: str,
        case_id: str | None,
        tin: int,
        tout: int,
        started: float,
        success: bool,
    ) -> None:
        latency = int((time.perf_counter() - started) * 1000)
        price_in, price_out = PRICES_PER_MTOK.get(self.model, (Decimal("0"), Decimal("0")))
        cost = (Decimal(tin) * price_in + Decimal(tout) * price_out) / Decimal(1_000_000)
        self.stats.calls += 1
        self.stats.failures += 0 if success else 1
        self.stats.tokens_in += tin
        self.stats.tokens_out += tout
        self.stats.cost += cost
        self.stats.latencies_ms.append(latency)
        if prompt_name == "extract_invoice" and success:
            self.stats.extraction_calls += 1
        if self.usage_sink is not None:
            try:
                self.usage_sink(
                    {
                        "case_id": case_id,
                        "agent": agent,
                        "provider": self.provider,
                        "model": self.model,
                        "prompt_name": prompt_name,
                        "prompt_version": version,
                        "tokens_in": tin,
                        "tokens_out": tout,
                        "latency_ms": latency,
                        "cost_estimate": cost,
                        "success": success,
                    }
                )
            except Exception:  # accounting must never break a case
                log.exception("usage sink failed")

    def usage_summary(self) -> dict[str, Any]:
        n = max(self.stats.extraction_calls, 1)
        return {
            "calls": self.stats.calls,
            "failures": self.stats.failures,
            "tokens_in": self.stats.tokens_in,
            "tokens_out": self.stats.tokens_out,
            "cost_total": float(self.stats.cost),  # report only
            "cost_per_invoice": float(self.stats.cost / n),
        }

    # ------------------------------------------------------------------ extraction
    def extract_invoice(
        self,
        masked_text: str,
        case_id: str | None,
        already_masked: bool = False,
        hints: Sequence[str] = (),
        session: PiiSession | None = None,
    ) -> ExtractedInvoice | None:
        """Text → ExtractedInvoice. Returns None if the document is not understood or the call fails."""
        del already_masked  # masking again is harmless; the gateway always masks
        try:
            out = self.llm_call(
                agent="intake",
                prompt_name="extract_invoice",
                variables={"document_text": masked_text, "hints": list(hints)},
                schema=LlmExtraction,
                case_id=case_id,
                session=session,
            )
        except LlmError:
            return None
        assert isinstance(out, LlmExtraction)
        source = "pdf_text" if self.provider == "mock" else "llm"
        return to_extracted(out, source)

    # ------------------------------------------------------------------ disambiguation
    def disambiguator(
        self, case_id: str | None
    ) -> Callable[[InvoiceLine, Sequence[Candidate]], Choice]:
        def choose(line: InvoiceLine, candidates: Sequence[Candidate]) -> Choice:
            variables = {
                "description": line.description,
                "hsn_code": line.hsn_code,
                "uom": line.uom,
                "candidates": [
                    {
                        "key": c.key,
                        "item_code": c.line.item_code,
                        "description": c.line.description,
                        "hsn_code": c.line.hsn_code,
                        "uom": c.line.uom,
                        "score": str(c.score),
                    }
                    for c in candidates
                ],
            }
            try:
                out = self.llm_call(
                    agent="matcher",
                    prompt_name="disambiguate_line",
                    variables=variables,
                    schema=DisambiguationOut,
                    case_id=case_id,
                )
            except LlmError:
                return Choice(None, Decimal("0"), "LLM unavailable; left unmatched for a human")
            assert isinstance(out, DisambiguationOut)
            try:
                conf = Decimal(out.confidence)
            except InvalidOperation:
                conf = Decimal("0")
            return Choice(out.candidate_key, conf, out.reason[:200])

        return choose

    # ------------------------------------------------------------------ writer
    def write_case(
        self,
        match: MatchResult | None,
        decision: Decision | None,
        extracted: ExtractedInvoice | None,
        vendor_name: str | None,
        case_id: str | None,
    ) -> Writeup:
        ctx = writer_context(match, decision, extracted, vendor_name)
        facts = json.dumps(ctx, indent=1, ensure_ascii=False)
        versions = {"write_case_summary": load_prompt("write_case_summary").version}
        generated_by = "mock" if self.provider == "mock" else "llm"
        try:
            summary = self.llm_call(
                agent="writer",
                prompt_name="write_case_summary",
                variables={"facts": facts, "context": ctx},
                schema=CaseSummaryOut,
                case_id=case_id,
            )
            assert isinstance(summary, CaseSummaryOut)
        except LlmError:
            return fallback_writeup(ctx)
        email = None
        if any(e["severity"] != "info" for e in ctx["exceptions"]):
            versions["write_vendor_email"] = load_prompt("write_vendor_email").version
            try:
                out = self.llm_call(
                    agent="writer",
                    prompt_name="write_vendor_email",
                    variables={"facts": facts, "context": ctx},
                    schema=VendorEmailOut,
                    case_id=case_id,
                )
                assert isinstance(out, VendorEmailOut)
                email = f"Subject: {out.subject}\n\n{out.body}"
            except LlmError:
                email = None
        return Writeup(
            summary=summary.summary,
            exception_explanations=[e.model_dump() for e in summary.explanations],
            email_draft=email,
            generated_by=generated_by,
            prompt_versions=versions,
        )


# ---------------------------------------------------------------------- helpers


def _dec(value: str | None) -> Decimal:
    if value is None or str(value).strip() == "":
        raise ValueError("missing number")
    # Models often write rates as "18%"; the % carries no information here.
    return to_decimal(str(value).replace("%", "").strip())


def _conf(value: str | None, default: str = "0.5") -> Decimal:
    try:
        c = Decimal(str(value if value is not None else default))
    except InvalidOperation:
        c = Decimal(default)
    return min(max(c, Decimal("0")), Decimal("1"))


def to_extracted(out: LlmExtraction, source: str) -> ExtractedInvoice | None:
    """Convert string-typed LLM output into the Decimal domain model. None if unusable."""
    if not out.document_recognized:
        return None
    try:
        conf = {fc.field: _conf(fc.confidence) for fc in out.field_confidence}
        lines = [
            InvoiceLine(
                line_no=ln.line_no,
                item_code=ln.item_code or None,
                description=ln.description,
                hsn_code=ln.hsn_code,
                qty=_dec(ln.qty),
                uom=ln.uom,
                unit_price=_dec(ln.unit_price),
                taxable_value=_dec(ln.taxable_value),
                gst_rate=_dec(ln.gst_rate),
                cgst_amount=_dec(ln.cgst_amount or "0"),
                sgst_amount=_dec(ln.sgst_amount or "0"),
                igst_amount=_dec(ln.igst_amount or "0"),
                line_total=_dec(ln.line_total),
                source=source,
                confidence=_conf(ln.confidence),
            )
            for ln in out.lines
        ]
        header_fields = (
            "invoice_number",
            "invoice_date",
            "supplier_gstin",
            "buyer_gstin",
            "place_of_supply_state_code",
            "po_reference",
            "irn",
            "subtotal_taxable",
            "cgst_total",
            "sgst_total",
            "igst_total",
            "round_off",
            "grand_total",
        )
        meta = {
            name: FieldMeta(source=source, confidence=conf.get(name, Decimal("0.5")))
            for name in header_fields
            if getattr(out, name) not in (None, "")
        }
        return ExtractedInvoice(
            invoice_number=(out.invoice_number or "").strip(),
            invoice_date=date.fromisoformat(str(out.invoice_date)),
            supplier_gstin=(out.supplier_gstin or "").strip().upper(),
            buyer_gstin=(out.buyer_gstin or None),
            place_of_supply_state_code=(out.place_of_supply_state_code or None),
            po_reference=(out.po_reference or None),
            irn=(out.irn or None),
            subtotal_taxable=_dec(out.subtotal_taxable),
            cgst_total=_dec(out.cgst_total or "0"),
            sgst_total=_dec(out.sgst_total or "0"),
            igst_total=_dec(out.igst_total or "0"),
            round_off=_dec(out.round_off or "0"),
            grand_total=_dec(out.grand_total),
            lines=lines,
            field_meta=meta,
            template=None if source == "llm" else "mock",
        )
    except (ValueError, TypeError, InvalidOperation):
        return None


def writer_context(
    match: MatchResult | None,
    decision: Decision | None,
    extracted: ExtractedInvoice | None,
    vendor_name: str | None,
) -> dict[str, Any]:
    """Plain-string facts for the Writer. Contains no bank details (rules never put them in)."""
    exceptions = [
        {"code": e.code.value, "severity": e.severity, "line_no": e.line_no, "message": e.message}
        for e in (match.exceptions if match else [])
    ]
    lines = match.line_matches if match else []
    return {
        "invoice_number": extracted.invoice_number if extracted else "(unreadable)",
        "invoice_date": extracted.invoice_date.isoformat() if extracted else "",
        "vendor_name": vendor_name or "the supplier",
        "grand_total": format_inr(extracted.grand_total) if extracted else "—",
        "po_numbers": ", ".join(match.po_numbers) if match else "",
        "line_count": len(lines) or (len(extracted.lines) if extracted else 0),
        "matched_count": sum(1 for lm in lines if lm.po_line_no is not None),
        "exceptions": exceptions,
        "exception_codes": ", ".join(dict.fromkeys(str(e["code"]) for e in exceptions)),
        "blocking_count": sum(1 for e in exceptions if e["severity"] != "info"),
        "decision_outcome": decision.outcome.value if decision else "HUMAN_REVIEW",
        "decision_reason": decision.reason
        if decision
        else "The document could not be read reliably, so a human must review it.",
        "autonomy_level": decision.autonomy_level if decision else "-",
        "has_bank_change": any(e["code"] == "BANK_DETAIL_CHANGE" for e in exceptions),
    }


def fallback_writeup(ctx: dict[str, Any]) -> Writeup:
    """Template write-up used when the LLM is unavailable."""
    summary = (
        f"Invoice {ctx['invoice_number']} from {ctx['vendor_name']} for Rs. "
        f"{ctx['grand_total']}. Decision: {ctx['decision_outcome']}. {ctx['decision_reason']}"
    )
    return Writeup(
        summary=summary,
        exception_explanations=[
            {"code": e["code"], "line_no": str(e["line_no"] or ""), "text": e["message"]}
            for e in ctx["exceptions"]
        ],
        email_draft=None,
        generated_by="fallback",
        prompt_versions={},
    )
