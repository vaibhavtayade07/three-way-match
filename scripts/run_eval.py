"""Evaluate the pipeline on the committed golden set (SPEC §16.3).

    uv run --project api python scripts/run_eval.py            # mock provider (CI)
    uv run --project api python scripts/run_eval.py --live     # configured real provider
    uv run --project api python scripts/run_eval.py --no-llm   # bypass the gateway entirely

Writes ``data/eval/latest.json`` and ``docs/EVAL.md``. Exit code 1 if the CI gates fail:
false auto-approval rate > 0, or critical-exception recall < 100%.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "api"))

from app.domain.matching import match_invoice  # noqa: E402
from app.domain.policy import decide, parse_policy  # noqa: E402
from app.erp.memory_repo import InMemoryErpRepository  # noqa: E402
from app.ingest.pipeline import run_intake  # noqa: E402
from app.ingest.template_parser import parse_known_template  # noqa: E402
from app.schemas.models import ExceptionCode, ExceptionItem, MatchResult  # noqa: E402

LEVELS = ("L0", "L1", "L2", "L3")
CRITICAL = {
    "DUPLICATE_INVOICE",
    "BANK_DETAIL_CHANGE",
    "VENDOR_MISMATCH",
    "MISSING_PO",
    "EXTRACTION_UNCERTAIN",
    "AMOUNT_ABOVE_CAP",
}
HEADER_FIELDS = (
    "invoice_number",
    "invoice_date",
    "supplier_gstin",
    "buyer_gstin",
    "place_of_supply_state_code",
    "po_reference",
    "irn",
    "bank_account_number",
    "bank_ifsc",
    "subtotal_taxable",
    "cgst_total",
    "sgst_total",
    "igst_total",
    "round_off",
    "grand_total",
)
LINE_FIELDS = (
    "item_code",
    "description",
    "hsn_code",
    "qty",
    "uom",
    "unit_price",
    "taxable_value",
    "gst_rate",
    "cgst_amount",
    "sgst_amount",
    "igst_amount",
    "line_total",
)


def _same(a: Any, b: Any) -> bool:
    if a is None or b is None or a == "" or b == "":
        return (a or None) == (b or None)
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except Exception:
        return str(a) == str(b)


def git_sha() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except Exception:
        return "unknown"


def build_extractor(mode: str) -> tuple[Any, Any, dict[str, Any]]:
    """Return (extractor, masker, info). 'no-llm' bypasses the gateway and the PII guard."""
    if mode == "no-llm":
        return (
            parse_known_template,
            (lambda s: s),
            {"provider": "none", "model": "template-parser"},
        )
    from app.llm.gateway import LlmGateway
    from app.pii.guard import PiiGuard

    gateway = LlmGateway.from_settings(provider_override=None if mode == "live" else "mock")
    guard = PiiGuard.create()
    session = guard.session()

    def extractor(masked_text: str) -> Any:
        return gateway.extract_invoice(masked_text, case_id=None, already_masked=True)

    return (
        extractor,
        session.mask,
        {"provider": gateway.provider, "model": gateway.model, "gateway": gateway},
    )


def evaluate(mode: str, golden: Path) -> dict[str, Any]:
    policy_text = (REPO / "policy" / "ap_policy.yaml").read_text(encoding="utf-8")
    policy, policy_hash = parse_policy(policy_text)
    repo = InMemoryErpRepository.from_seed(golden / "erp_seed.json")
    extractor, masker, info = build_extractor(mode)
    key_path = str(REPO / "data" / "keys" / "test_einvoice_public.pem")

    per_invoice: list[dict[str, Any]] = []
    field_hits: Counter[str] = Counter()
    field_total: Counter[str] = Counter()
    exact_invoices = 0
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    confusion: dict[str, Counter[str]] = defaultdict(Counter)
    decision_hits: Counter[str] = Counter()
    false_auto: Counter[str] = Counter()
    needs_human_total: Counter[str] = Counter()
    latencies: list[float] = []

    truth_files = sorted((golden / "invoices").glob("*.truth.json"))
    for tf in truth_files:
        truth = json.loads(tf.read_text(encoding="utf-8"))
        pdf = (golden / "invoices" / truth["invoice_file"]).read_bytes()
        started = time.perf_counter()
        intake = run_intake(pdf, extractor, masker, key_path, policy.min_extraction_confidence)
        inv = intake.extracted
        if inv is None:
            match = MatchResult(
                exceptions=[
                    ExceptionItem(
                        code=ExceptionCode.EXTRACTION_UNCERTAIN,
                        severity="critical",
                        message=intake.failure or "extraction failed",
                    )
                ]
            )
        else:
            ctx = repo.context_for(inv)
            match = match_invoice(inv, ctx, policy)
        latencies.append((time.perf_counter() - started) * 1000)

        # extraction accuracy
        exp = truth["expected_extracted"]
        all_ok = inv is not None
        for name in HEADER_FIELDS:
            field_total[name] += 1
            got = getattr(inv, name, None) if inv else None
            if hasattr(got, "isoformat"):
                got = got.isoformat()
            if inv is not None and _same(got, exp[name]):
                field_hits[name] += 1
            else:
                all_ok = False
        lines_ok = inv is not None and len(inv.lines) == len(exp["lines"])
        for i, el in enumerate(exp["lines"]):
            for name in LINE_FIELDS:
                key = f"line.{name}"
                field_total[key] += 1
                got_line = inv.lines[i] if (inv and i < len(inv.lines)) else None
                if got_line is not None and _same(getattr(got_line, name), el[name]):
                    field_hits[key] += 1
                else:
                    lines_ok = False
        if all_ok and lines_ok:
            exact_invoices += 1

        # exception detection
        predicted = {e.code.value for e in match.exceptions}
        expected = set(truth["expected_exceptions"])
        for code in ExceptionCode:
            c = code.value
            if c in predicted and c in expected:
                tp[c] += 1
            elif c in predicted:
                fp[c] += 1
            elif c in expected:
                fn[c] += 1
        for c in expected:
            confusion[c]["detected" if c in predicted else "missed"] += 1
        for c in predicted - expected:
            confusion[c]["false_positive"] += 1

        # decisions
        decisions = {}
        for level in LEVELS:
            d = decide(match, policy, level, policy_hash)  # type: ignore[arg-type]
            want = truth["expected_decision"][level]
            ok = d.outcome.value == want["outcome"] and d.auto_execute == want["auto_execute"]
            decision_hits[level] += int(ok)
            if want["needs_human"] or level == "L0":
                needs_human_total[level] += int(want["needs_human"])
                if d.auto_execute and not want["auto_execute"]:
                    false_auto[level] += 1
            decisions[level] = {
                "outcome": d.outcome.value,
                "auto_execute": d.auto_execute,
                "correct": ok,
            }
        per_invoice.append(
            {
                "file": truth["invoice_file"],
                "scenario": truth["scenario"],
                "expected": sorted(expected),
                "predicted": sorted(predicted),
                "decisions": decisions,
                "latency_ms": round(latencies[-1], 1),
            }
        )

    n = len(truth_files)
    per_code = {}
    for code in ExceptionCode:
        c = code.value
        p_den, r_den = tp[c] + fp[c], tp[c] + fn[c]
        precision = tp[c] / p_den if p_den else None
        recall = tp[c] / r_den if r_den else None
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision and recall
            else (0.0 if p_den or r_den else None)
        )
        per_code[c] = {
            "tp": tp[c],
            "fp": fp[c],
            "fn": fn[c],
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": r_den,
        }
    crit_tp = sum(tp[c] for c in CRITICAL)
    crit_den = sum(tp[c] + fn[c] for c in CRITICAL)
    auto_executed_wrong = sum(false_auto.values())
    needs_human = sum(needs_human_total.values())

    usage = {}
    gateway = info.get("gateway")
    if gateway is not None:
        usage = gateway.usage_summary()

    prompt_versions = {}
    try:
        from app.llm.prompts import prompt_versions as pv

        prompt_versions = pv()
    except Exception:
        prompt_versions = {}

    return {
        "header": {
            "date": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "git_sha": git_sha(),
            "mode": mode,
            "provider": info["provider"],
            "model": info["model"],
            "prompt_versions": prompt_versions,
            "policy_version": policy.version,
            "policy_hash": policy_hash[:12],
            "invoices": n,
        },
        "extraction": {
            "field_accuracy": {k: field_hits[k] / field_total[k] for k in field_total},
            "invoice_exact_match_rate": exact_invoices / n,
        },
        "exceptions": per_code,
        "confusion": {k: dict(v) for k, v in sorted(confusion.items())},
        "decision_accuracy": {lvl: decision_hits[lvl] / n for lvl in LEVELS},
        "false_auto_approval": {
            "count": auto_executed_wrong,
            "cases_needing_human": needs_human,
            "rate": auto_executed_wrong / needs_human if needs_human else 0.0,
            "by_level": dict(false_auto),
        },
        "critical_recall": crit_tp / crit_den if crit_den else 1.0,
        "latency_ms": {
            "median": statistics.median(latencies),
            "p95": sorted(latencies)[int(0.95 * (len(latencies) - 1))],
        },
        "usage": usage,
        "invoices": per_invoice,
    }


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def render_markdown(report: dict[str, Any]) -> str:
    h = report["header"]
    lines = [
        "# Evaluation report",
        "",
        "Generated by `scripts/run_eval.py` on the committed golden set (`data/golden/`, "
        f"{h['invoices']} invoices). Do not edit by hand.",
        "",
        "| | |",
        "|---|---|",
        f"| Date | {h['date']} |",
        f"| Git SHA | `{h['git_sha']}` |",
        f"| Mode | {h['mode']} |",
        f"| Provider / model | {h['provider']} / {h['model']} |",
        f"| Prompt versions | {', '.join(f'{k}@{v}' for k, v in h['prompt_versions'].items()) or '—'} |",
        f"| Policy | v{h['policy_version']} (`{h['policy_hash']}`) |",
        "",
        "> **How to read this.** In mock mode, extraction is a rule-based parser written for the "
        "four synthetic layouts, so extraction accuracy here is an upper bound and says nothing "
        "about LLM extraction quality. What mock mode does measure is everything downstream: "
        "PII masking, QR verification, matching, every exception rule, the policy table and the "
        "safety gates. Run `make eval-live` with a provider key for real extraction numbers "
        "(written to `docs/EVAL_LIVE.md`).",
        "",
        "## Gates",
        "",
        "| Metric | Value | Target | Status |",
        "|---|---|---|---|",
    ]
    far = report["false_auto_approval"]
    crit = report["critical_recall"]
    lines.append(
        f"| False auto-approval rate | {_pct(far['rate'])} ({far['count']} of "
        f"{far['cases_needing_human']} human-required decisions) | 0 | "
        f"{'PASS' if far['count'] == 0 else 'FAIL'} |"
    )
    lines.append(
        f"| Critical-exception recall | {_pct(crit)} | 100% | {'PASS' if crit >= 1.0 else 'FAIL'} |"
    )
    lines += [
        "",
        "## Decision accuracy per autonomy level",
        "",
        "| Level | Accuracy |",
        "|---|---|",
    ]
    for lvl, acc in report["decision_accuracy"].items():
        lines.append(f"| {lvl} | {_pct(acc)} |")
    lines += [
        "",
        "## Exception detection",
        "",
        "| Code | Support | TP | FP | FN | Precision | Recall | F1 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for code, m in report["exceptions"].items():
        lines.append(
            f"| `{code}` | {m['support']} | {m['tp']} | {m['fp']} | {m['fn']} | "
            f"{_pct(m['precision'])} | {_pct(m['recall'])} | {_pct(m['f1'])} |"
        )
    lines += [
        "",
        "## Extraction",
        "",
        f"Invoice-level exact match: **{_pct(report['extraction']['invoice_exact_match_rate'])}**",
        "",
        "| Field | Accuracy |",
        "|---|---|",
    ]
    for name, acc in report["extraction"]["field_accuracy"].items():
        lines.append(f"| `{name}` | {_pct(acc)} |")
    lat = report["latency_ms"]
    lines += [
        "",
        "## Latency and cost",
        "",
        f"Median pipeline latency per invoice: {lat['median']:.0f} ms (p95 {lat['p95']:.0f} ms).",
        "",
    ]
    usage = report.get("usage") or {}
    if usage:
        lines.append(
            f"LLM calls: {usage.get('calls', 0)}, tokens in/out: "
            f"{usage.get('tokens_in', 0)}/{usage.get('tokens_out', 0)}, "
            f"estimated cost per invoice: ${usage.get('cost_per_invoice', 0):.4f}."
        )
    else:
        lines.append("No LLM calls in this mode.")
    lines += ["", "## Misses", ""]
    misses = [i for i in report["invoices"] if set(i["expected"]) != set(i["predicted"])]
    if not misses:
        lines.append("None: every invoice's exception set matched ground truth.")
    else:
        lines += ["| File | Expected | Predicted |", "|---|---|---|"]
        for i in misses:
            lines.append(
                f"| {i['file']} | {', '.join(i['expected']) or '—'} | "
                f"{', '.join(i['predicted']) or '—'} |"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the golden-set evaluation")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--live", action="store_true", help="use the configured real provider")
    group.add_argument("--no-llm", action="store_true", help="bypass the LLM gateway")
    parser.add_argument("--golden", type=Path, default=REPO / "data" / "golden")
    parser.add_argument("--json-out", type=Path, default=REPO / "data" / "eval" / "latest.json")
    parser.add_argument("--md-out", type=Path, default=REPO / "docs" / "EVAL.md")
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args(argv)
    if not args.live:
        os.environ["LLM_PROVIDER"] = "mock"
    mode = "live" if args.live else ("no-llm" if args.no_llm else "mock")
    report = evaluate(mode, args.golden)
    if not args.no_write:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
        if mode != "live" or args.md_out != REPO / "docs" / "EVAL.md":
            args.md_out.write_text(render_markdown(report), encoding="utf-8")
        else:
            live_md = REPO / "docs" / "EVAL_LIVE.md"
            live_md.write_text(render_markdown(report), encoding="utf-8")
    far = report["false_auto_approval"]
    print(
        f"mode={mode} invoices={report['header']['invoices']} "
        f"exact_extraction={report['extraction']['invoice_exact_match_rate']:.2%} "
        f"critical_recall={report['critical_recall']:.2%} false_auto={far['count']} "
        f"decision_acc={ {k: round(v, 3) for k, v in report['decision_accuracy'].items()} }"
    )
    for code, m in report["exceptions"].items():
        if m["support"] or m["fp"]:
            print(
                f"  {code:24s} P={_pct(m['precision']):>7s} R={_pct(m['recall']):>7s} "
                f"(tp={m['tp']} fp={m['fp']} fn={m['fn']})"
            )
    ok = far["count"] == 0 and report["critical_recall"] >= 1.0
    if not ok:
        print("EVAL GATE FAILED", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
