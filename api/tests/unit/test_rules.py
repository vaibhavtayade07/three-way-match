"""Every exception rule in SPEC §7, positive and negative."""

from datetime import date
from decimal import Decimal

from app.domain.matching import Candidate, Choice, match_invoice
from app.schemas.models import FieldMeta, LineOverride, MemoryRef, PoLine
from tests import factories as f

D = Decimal
POLICY, _ = f.policy()


def codes(result):  # type: ignore[no-untyped-def]
    return {e.code.value: e.severity for e in result.exceptions}


def run(inv=None, ctx=None, **kw):  # type: ignore[no-untyped-def]
    return match_invoice(inv or f.invoice(), ctx or f.context(), POLICY, **kw)


def test_clean_match_has_no_exceptions() -> None:
    result = run()
    assert result.exceptions == []
    assert all(lm.status == "ok" for lm in result.line_matches)
    assert result.line_matches[0].allocations[0].qty == D("1000")


def test_price_variance_minor_within_tolerance() -> None:
    inv = f.invoice(
        [f.inv_line(1, "Hex Bolt M8x40 Zinc Plated", "73181500", "1000", "6.60", code="BLT-0840")]
    )
    # 0.10 × 1000 = ₹100 impact and 1.54% → within both tolerances → minor
    assert codes(run(inv)) == {"PRICE_VARIANCE": "minor"}
    inv = f.invoice(
        [f.inv_line(1, "Hex Bolt M8x40 Zinc Plated", "73181500", "1000", "6.64", code="BLT-0840")]
    )
    assert codes(run(inv)) == {"PRICE_VARIANCE": "major"}  # 2.15% > 2%


def test_price_variance_boundaries() -> None:
    p = f.po(
        [
            PoLine(
                line_no=1,
                item_code="X-1",
                description="Widget",
                hsn_code="1234",
                uom="NOS",
                qty_ordered=D("100"),
                unit_price=D("100.00"),
                gst_rate=D("18"),
            )
        ]
    )
    ctx = f.context(p)
    within = f.invoice([f.inv_line(1, "Widget", "1234", "100", "102.00", code="X-1")])
    assert codes(run(within, ctx)) == {"PRICE_VARIANCE": "minor"}  # exactly 2.0%, ₹200
    above_pct = f.invoice([f.inv_line(1, "Widget", "1234", "100", "102.01", code="X-1")])
    assert codes(run(above_pct, ctx)) == {"PRICE_VARIANCE": "major"}
    lower = f.invoice([f.inv_line(1, "Widget", "1234", "100", "99.00", code="X-1")])
    assert codes(run(lower, ctx)) == {"PRICE_VARIANCE": "minor"}


def test_price_variance_abs_tolerance_is_per_invoice() -> None:
    p = f.po(
        [
            PoLine(
                line_no=1,
                item_code="X-1",
                description="Widget",
                hsn_code="1234",
                uom="NOS",
                qty_ordered=D("6000"),
                unit_price=D("100.00"),
                gst_rate=D("18"),
            )
        ]
    )
    inv = f.invoice([f.inv_line(1, "Widget", "1234", "6000", "101.00", code="X-1")])
    # 1% but ₹6,000 impact > ₹5,000
    assert codes(run(inv, f.context(p))) == {"PRICE_VARIANCE": "major"}


def test_qty_over_billed() -> None:
    inv = f.invoice(
        [f.inv_line(1, "Hex Bolt M8x40 Zinc Plated", "73181500", "1100", "6.50", code="BLT-0840")]
    )
    assert codes(run(inv)) == {"QTY_OVER_BILLED": "major"}


def test_qty_over_billed_counts_already_invoiced() -> None:
    ctx = f.context(already_invoiced={"PO-1#1": D("600")})
    inv = f.invoice(
        [f.inv_line(1, "Hex Bolt M8x40 Zinc Plated", "73181500", "500", "6.50", code="BLT-0840")]
    )
    assert codes(run(inv, ctx)) == {"QTY_OVER_BILLED": "major"}


def test_partial_delivery_is_info_only() -> None:
    p = f.po()
    ctx = f.context(p, [f.grn_for(p, D("0.6"))])
    inv = f.invoice(
        [f.inv_line(1, "Hex Bolt M8x40 Zinc Plated", "73181500", "600", "6.50", code="BLT-0840")]
    )
    result = run(inv, ctx)
    assert codes(result) == {"PARTIAL_DELIVERY": "info"}
    assert result.blocking == []


def test_rejected_goods_billed() -> None:
    p = f.po()
    ctx = f.context(p, [f.grn_for(p, rejected={1: D("100")})])
    inv = f.invoice(
        [f.inv_line(1, "Hex Bolt M8x40 Zinc Plated", "73181500", "1000", "6.50", code="BLT-0840")]
    )
    assert codes(run(inv, ctx)) == {"REJECTED_GOODS_BILLED": "major"}


def test_tax_rate_mismatch() -> None:
    inv = f.invoice(
        [
            f.inv_line(
                1,
                "Hex Bolt M8x40 Zinc Plated",
                "73181500",
                "1000",
                "6.50",
                rate="28",
                code="BLT-0840",
            )
        ]
    )
    assert codes(run(inv)) == {"TAX_RATE_MISMATCH": "major"}


def test_tax_split_error_igst_on_intra_state() -> None:
    inv = f.invoice(
        [
            f.inv_line(
                1,
                "Hex Bolt M8x40 Zinc Plated",
                "73181500",
                "1000",
                "6.50",
                intra=False,
                code="BLT-0840",
            )
        ]
    )
    assert codes(run(inv)) == {"TAX_SPLIT_ERROR": "major"}


def test_tax_split_error_cgst_on_inter_state() -> None:
    other = f.gstin("29", "AAPCK1234K")
    v = f.vendor(gstin=other, state_code="29")
    inv = f.invoice(supplier_gstin=other)
    assert codes(run(inv, f.context(v=v))) == {"TAX_SPLIT_ERROR": "major"}


def test_arithmetic_minor_and_major() -> None:
    base = f.invoice()
    minor = base.model_copy(update={"grand_total": base.grand_total + D("1.00")})
    assert codes(run(minor)) == {"ARITHMETIC_ERROR": "minor"}
    major = base.model_copy(update={"grand_total": base.grand_total + D("1.01")})
    assert codes(run(major)) == {"ARITHMETIC_ERROR": "major"}


def test_arithmetic_round_off_limit() -> None:
    base = f.invoice()
    bad = base.model_copy(
        update={"round_off": D("1.50"), "grand_total": base.grand_total + D("1.50")}
    )
    assert "ARITHMETIC_ERROR" in codes(run(bad))


def test_qr_text_mismatch() -> None:
    inv = f.invoice(qr_text_mismatches={"invoice_number": {"qr": "A", "pdf_text": "B"}})
    assert codes(run(inv)) == {"QR_TEXT_MISMATCH": "major"}


def test_unmatched_line() -> None:
    lines = [*f.invoice().lines, f.inv_line(3, "Chrome Plated Exhaust Tip", "87089900", "5", "900")]
    assert codes(run(f.invoice(lines))) == {"UNMATCHED_LINE": "major"}


def test_missing_grn() -> None:
    assert codes(run(ctx=f.context(grns=[]))) == {"MISSING_GRN": "major"}


def test_missing_po_when_nothing_matches() -> None:
    inv = f.invoice(
        [f.inv_line(1, "Brake Disc Rotor 280mm", "87083000", "5", "1450", rate="28")],
        po_reference="PO-404",
    )
    ctx = f.context(referenced_po_found=False, referenced_po_vendor_id=None)
    result = run(inv, ctx)
    assert codes(result) == {"MISSING_PO": "critical"}


def test_missing_po_when_vendor_unknown() -> None:
    inv = f.invoice(po_reference=None)
    ctx = f.context(
        v=f.vendor(),
        vendor=None,
        gstin_in_master=False,
        gstin_vendor_id=None,
        purchase_orders=[],
        grns=[],
        referenced_po_found=False,
    )
    assert codes(run(inv, ctx)) == {"VENDOR_MISMATCH": "critical", "MISSING_PO": "critical"}


def test_duplicate_by_normalised_number() -> None:
    ctx = f.context(prior_invoices=[f.prior("KF-26-27-42", "1.00", date(2026, 1, 1))])
    assert codes(run(ctx=ctx)) == {"DUPLICATE_INVOICE": "critical"}


def test_duplicate_by_amount_within_window() -> None:
    inv = f.invoice()
    ctx = f.context(prior_invoices=[f.prior("OTHER-1", str(inv.grand_total), date(2026, 11, 12))])
    assert codes(run(inv, ctx)) == {"DUPLICATE_INVOICE": "critical"}
    far = f.context(prior_invoices=[f.prior("OTHER-1", str(inv.grand_total), date(2026, 11, 13))])
    assert codes(run(inv, far)) == {}


def test_duplicate_ignores_other_vendors() -> None:
    ctx = f.context(prior_invoices=[f.prior("KF/26-27/0042", "1.00", date(2026, 1, 1), "v2")])
    assert codes(run(ctx=ctx)) == {}


def test_vendor_mismatch_bad_checksum() -> None:
    bad = f.VENDOR_GSTIN[:14] + ("A" if f.VENDOR_GSTIN[14] != "A" else "B")
    inv = f.invoice(supplier_gstin=bad)
    ctx = f.context(gstin_in_master=False, gstin_vendor_id=None, vendor_resolved_by="po_reference")
    assert codes(run(inv, ctx))["VENDOR_MISMATCH"] == "critical"


def test_vendor_mismatch_unknown_gstin() -> None:
    other = f.gstin("27", "ZZZPK1234K")
    ctx = f.context(gstin_in_master=False, gstin_vendor_id=None, vendor_resolved_by="po_reference")
    assert codes(run(f.invoice(supplier_gstin=other), ctx)) == {"VENDOR_MISMATCH": "critical"}


def test_vendor_mismatch_po_belongs_to_other_vendor() -> None:
    ctx = f.context(referenced_po_vendor_id="v2")
    assert codes(run(ctx=ctx)) == {"VENDOR_MISMATCH": "critical"}


def test_bank_detail_change_account_and_ifsc() -> None:
    inv = f.invoice(bank_account_number="999999999999")
    result = run(inv)
    assert codes(result) == {"BANK_DETAIL_CHANGE": "critical"}
    assert "999999999999" not in result.exceptions[0].message
    assert "999999999999" not in str(result.exceptions[0].details)
    assert codes(run(f.invoice(bank_ifsc="ICIC0000001"))) == {"BANK_DETAIL_CHANGE": "critical"}
    same = f.invoice(bank_account_number="123456789012", bank_ifsc="HDFC0001234")
    assert codes(run(same)) == {}


def test_extraction_uncertain() -> None:
    inv = f.invoice(validation_issues=["line 1 confidence 0.5 < 0.85"])
    assert codes(run(inv)) == {"EXTRACTION_UNCERTAIN": "critical"}


def test_amount_above_cap() -> None:
    p = f.po(
        [
            PoLine(
                line_no=1,
                item_code="X-1",
                description="Gearbox",
                hsn_code="1234",
                uom="NOS",
                qty_ordered=D("1000"),
                unit_price=D("1000.00"),
                gst_rate=D("18"),
            )
        ]
    )
    inv = f.invoice([f.inv_line(1, "Gearbox", "1234", "1000", "1000.00", code="X-1")])
    assert codes(run(inv, f.context(p))) == {"AMOUNT_ABOVE_CAP": "critical"}


def test_fuzzy_match_without_item_code() -> None:
    inv = f.invoice([f.inv_line(1, "HEX BOLT M8X40 ZINC PLATED OEM", "73181500", "1000", "6.50")])
    result = run(inv)
    assert result.line_matches[0].method == "fuzzy"
    assert result.line_matches[0].po_line_no == 1
    assert codes(result) == {}


def test_ambiguous_line_uses_disambiguator_and_verifies_hsn_uom() -> None:
    inv = f.invoice([f.inv_line(1, "Hexagon bolt 8x40 ZP", "73181500", "1000", "6.50")])
    seen: list[list[str]] = []

    def pick_first(line, cands):  # type: ignore[no-untyped-def]
        seen.append([c.key for c in cands])
        return Choice(cands[0].key, D("0.9"), "test")

    result = run(inv, disambiguate=pick_first)
    assert seen, "disambiguator should be consulted for a mid-band score"
    assert result.line_matches[0].method == "llm"

    def pick_wrong_hsn(line, cands: list[Candidate]):  # type: ignore[no-untyped-def]
        nut = next(c for c in cands if c.line.item_code == "NUT-0800")
        return Choice(nut.key, D("0.99"), "confidently wrong")

    result = run(inv, disambiguate=pick_wrong_hsn)
    assert result.line_matches[0].status == "unmatched"


def test_disambiguator_none_means_unmatched() -> None:
    inv = f.invoice([f.inv_line(1, "Hexagon bolt 8x40 ZP", "73181500", "1000", "6.50")])
    result = run(inv, disambiguate=lambda line, c: Choice(None, D("0"), "none fits"))
    assert codes(result) == {"MISSING_PO": "critical"}


def test_human_override_wins() -> None:
    inv = f.invoice([f.inv_line(1, "Mystery part", "73181500", "1000", "6.50")])
    result = run(inv, overrides=[LineOverride(invoice_line_no=1, po_number="PO-1", po_line_no=1)])
    assert result.line_matches[0].method == "human"
    assert codes(result) == {}


def test_memory_alias_matches_and_is_reported() -> None:
    inv = f.invoice([f.inv_line(1, "MS BLT 8x40 ZP", "73181500", "1000", "6.50")])
    assert codes(run(inv)) == {"MISSING_PO": "critical"}
    mem = MemoryRef(
        id="12",
        kind="description_alias",
        scope="vendor",
        vendor_id="v1",
        content={"alias": "MS BLT 8x40 ZP", "item_code": "BLT-0840"},
    )
    result = run(inv, memory=[mem])
    assert codes(result) == {}
    assert result.line_matches[0].method == "memory"
    assert result.applied_memory_ids == ["12"]


def test_tolerance_memory_only_tightens() -> None:
    p = f.po(
        [
            PoLine(
                line_no=1,
                item_code="X-1",
                description="Widget",
                hsn_code="1234",
                uom="NOS",
                qty_ordered=D("100"),
                unit_price=D("100.00"),
                gst_rate=D("18"),
            )
        ]
    )
    inv = f.invoice([f.inv_line(1, "Widget", "1234", "100", "101.50", code="X-1")])
    loosen = MemoryRef(
        id="1",
        kind="tolerance_hint",
        scope="vendor",
        vendor_id="v1",
        content={"price_tolerance_pct": "10"},
    )
    assert codes(run(inv, f.context(p), memory=[loosen])) == {"PRICE_VARIANCE": "minor"}
    tighten = MemoryRef(
        id="2",
        kind="tolerance_hint",
        scope="vendor",
        vendor_id="v1",
        content={"price_tolerance_pct": "1.0"},
    )
    assert codes(run(inv, f.context(p), memory=[tighten])) == {"PRICE_VARIANCE": "major"}
    big = f.invoice([f.inv_line(1, "Widget", "1234", "100", "150.00", code="X-1")])
    assert codes(run(big, f.context(p), memory=[loosen])) == {"PRICE_VARIANCE": "major"}


def test_field_meta_is_kept() -> None:
    inv = f.invoice(field_meta={"invoice_number": FieldMeta(source="qr", confidence=D("1"))})
    assert run(inv).exceptions == []


def test_confidence_gate_covers_required_fields_and_lines() -> None:
    from app.domain.validation import validate_extraction

    low = FieldMeta(source="llm", confidence=D("0.5"))
    optional_low = f.invoice(field_meta={"cgst_total": low})
    assert validate_extraction(optional_low, None, D("0.85")) == []
    required_low = f.invoice(field_meta={"grand_total": low})
    assert validate_extraction(required_low, None, D("0.85")) == [
        "field 'grand_total' confidence 0.5 < 0.85"
    ]
    line_low = f.invoice()
    line_low.lines[0].confidence = D("0.5")
    assert any("line 1 confidence" in i for i in validate_extraction(line_low, None, D("0.85")))


def test_llm_rate_strings_with_percent_are_parsed() -> None:
    from app.llm.gateway import _dec

    assert _dec("18%") == D("18")
    assert _dec(" 5 % ") == D("5")
