"""Indian GST arithmetic (SPEC §5.5). Every function is Decimal-in, Decimal-out."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.domain.money import ZERO, q2

VALID_GST_RATES = (Decimal("0"), Decimal("5"), Decimal("12"), Decimal("18"), Decimal("28"))
HUNDRED = Decimal("100")
TWO = Decimal("2")


@dataclass(frozen=True)
class TaxSplit:
    """Tax amounts for one line."""

    cgst: Decimal
    sgst: Decimal
    igst: Decimal

    @property
    def total(self) -> Decimal:
        return self.cgst + self.sgst + self.igst


def is_intra_state(supplier_state_code: str, place_of_supply_state_code: str) -> bool:
    """Intra-state when supplier state equals place of supply."""
    return supplier_state_code == place_of_supply_state_code


def taxable_value(qty: Decimal, unit_price: Decimal) -> Decimal:
    """``qty × unit_price`` rounded to 2 dp, ROUND_HALF_UP."""
    return q2(qty * unit_price)


def tax_amount(taxable: Decimal, rate: Decimal) -> Decimal:
    """``taxable × rate / 100`` rounded to 2 dp, ROUND_HALF_UP."""
    return q2(taxable * rate / HUNDRED)


def split_tax(taxable: Decimal, rate: Decimal, intra_state: bool) -> TaxSplit:
    """Split GST into CGST+SGST (each = rate/2) for intra-state, IGST otherwise."""
    if intra_state:
        half = q2(taxable * (rate / TWO) / HUNDRED)
        return TaxSplit(cgst=half, sgst=half, igst=ZERO)
    return TaxSplit(cgst=ZERO, sgst=ZERO, igst=tax_amount(taxable, rate))


def acceptable_halves(taxable: Decimal, rate: Decimal) -> set[Decimal]:
    """Both common rounding conventions for a CGST/SGST half (see DECISIONS.md D-007)."""
    return {q2(taxable * (rate / TWO) / HUNDRED), q2(tax_amount(taxable, rate) / TWO)}
