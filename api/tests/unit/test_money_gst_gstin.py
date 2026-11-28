from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.gst import acceptable_halves, is_intra_state, split_tax, tax_amount, taxable_value
from app.domain.gstin import (
    gstin_check_char,
    is_valid_gstin,
    is_valid_ifsc,
    is_valid_pan,
    pan_from_gstin,
    state_code,
)
from app.domain.money import format_inr, q2, to_decimal
from app.domain.normalize import normalize_invoice_number

D = Decimal


class TestGstin:
    @pytest.mark.parametrize("value", ["27AAPFU0939F1ZV", "29AAGCB7383J1Z4"])
    def test_known_real_gstins_validate(self, value: str) -> None:
        assert is_valid_gstin(value)

    @pytest.mark.parametrize(
        "value",
        [
            "27AAPFU0939F1ZX",
            "07AAACH7409R1ZZ",
            "27AAPFU0939F1Z",
            "",
            "99AAPFU0939F1AV",
            "27aapfu0939f1zv",
        ],
    )
    def test_invalid(self, value: str) -> None:
        assert not is_valid_gstin(value)

    def test_check_char_round_trip(self) -> None:
        first = "33ABCDE1234F1Z"
        assert is_valid_gstin(first + gstin_check_char(first))

    def test_every_single_char_change_is_detected(self) -> None:
        good = "27AAPFU0939F1ZV"
        for pos in range(14):
            for ch in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ":
                if ch == good[pos]:
                    continue
                mutated = good[:pos] + ch + good[pos + 1 :]
                if is_valid_gstin(mutated):
                    pytest.fail(f"undetected change at {pos}: {mutated}")

    def test_helpers(self) -> None:
        assert state_code("27AAPFU0939F1ZV") == "27"
        assert pan_from_gstin("27AAPFU0939F1ZV") == "AAPFU0939F"
        assert is_valid_pan("AAPFU0939F")
        assert not is_valid_pan("AAPFU0939")
        assert is_valid_ifsc("HDFC0001234")
        assert not is_valid_ifsc("HDFC1001234")

    def test_wrong_length_raises(self) -> None:
        with pytest.raises(ValueError):
            gstin_check_char("27AAPFU")


class TestMoney:
    def test_float_rejected(self) -> None:
        with pytest.raises(TypeError):
            to_decimal(1.5)

    def test_bool_rejected(self) -> None:
        with pytest.raises(TypeError):
            to_decimal(True)

    def test_parsing(self) -> None:
        assert to_decimal("1,23,456.78") == D("123456.78")
        assert to_decimal("₹ 10.00") == D("10.00")
        assert to_decimal("(0.40)") == D("-0.40")
        assert to_decimal(7) == D(7)
        with pytest.raises(ValueError):
            to_decimal("abc")
        with pytest.raises(TypeError):
            to_decimal([1])

    def test_round_half_up(self) -> None:
        assert q2(D("2.345")) == D("2.35")
        assert q2(D("2.344")) == D("2.34")
        assert q2(D("-2.345")) == D("-2.35")

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("0", "0.00"),
            ("999.5", "999.50"),
            ("1000", "1,000.00"),
            ("123456", "1,23,456.00"),
            ("12345678.9", "1,23,45,678.90"),
            ("-1234567", "-12,34,567.00"),
        ],
    )
    def test_indian_format(self, value: str, expected: str) -> None:
        assert format_inr(D(value)) == expected


class TestGst:
    def test_taxable_and_tax(self) -> None:
        assert taxable_value(D("3"), D("33.335")) == D("100.01")
        assert tax_amount(D("100.01"), D("18")) == D("18.00")

    def test_intra_split_is_half_rate_each(self) -> None:
        split = split_tax(D("1000.00"), D("18"), intra_state=True)
        assert (split.cgst, split.sgst, split.igst) == (D("90.00"), D("90.00"), D("0"))

    def test_inter_split_is_igst(self) -> None:
        split = split_tax(D("1000.00"), D("28"), intra_state=False)
        assert (split.cgst, split.sgst, split.igst) == (D("0"), D("0"), D("280.00"))
        assert split.total == D("280.00")

    def test_intra_state(self) -> None:
        assert is_intra_state("27", "27")
        assert not is_intra_state("29", "27")

    def test_acceptable_halves_cover_both_conventions(self) -> None:
        halves = acceptable_halves(D("100.05"), D("5"))
        assert D("2.50") in halves  # 100.05 * 2.5% = 2.50125 → 2.50

    @given(
        qty=st.integers(min_value=1, max_value=10_000),
        paise=st.integers(min_value=1, max_value=10_000_000),
        rate=st.sampled_from(["0", "5", "12", "18", "28"]),
        intra=st.booleans(),
    )
    def test_property_line_reconciles_and_stays_decimal(
        self, qty: int, paise: int, rate: str, intra: bool
    ) -> None:
        price = D(paise) / 100
        tv = taxable_value(D(qty), price)
        split = split_tax(tv, D(rate), intra)
        for value in (tv, split.cgst, split.sgst, split.igst, split.total):
            assert isinstance(value, Decimal)
            assert value == q2(value)
        assert abs(split.total - tax_amount(tv, D(rate))) <= D("0.01")
        if intra:
            assert split.cgst == split.sgst and split.igst == 0
        else:
            assert split.cgst == split.sgst == 0


class TestNormalize:
    @pytest.mark.parametrize(
        ("a", "b"),
        [
            ("INV/2025-00042", "inv-2025-42"),
            ("KB0100", "KB 000100"),
            ("GB/26-27/0101", "GB-26-27-101"),
            ("INV-2026-00102", "INV/2026/102"),
        ],
    )
    def test_equivalent(self, a: str, b: str) -> None:
        assert normalize_invoice_number(a) == normalize_invoice_number(b)

    def test_different(self) -> None:
        assert normalize_invoice_number("INV-0042") != normalize_invoice_number("INV-0043")

    def test_empty_and_zero(self) -> None:
        assert normalize_invoice_number("") == ""
        assert normalize_invoice_number("000") == "0"
