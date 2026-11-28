"""Money and quantity helpers. Decimal only; floats are rejected outright."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")
QTY_STEP = Decimal("0.001")
ZERO = Decimal("0")


def to_decimal(value: object) -> Decimal:
    """Convert a str/int/Decimal to Decimal. Floats raise TypeError (invariant §4.1).

    Strings may contain Indian digit grouping (``1,23,456.00``) and a leading ₹.
    """
    if isinstance(value, bool):
        raise TypeError("bool is not a money value")
    if isinstance(value, float):  # float-guard: the only allowed mention
        raise TypeError("float is not allowed for money or quantity; use str or Decimal")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").replace("₹", "").replace("Rs.", "").strip()
        if cleaned.startswith("(") and cleaned.endswith(")"):
            cleaned = "-" + cleaned[1:-1]
        try:
            return Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"not a number: {value!r}") from exc
    raise TypeError(f"unsupported type for money: {type(value).__name__}")


def q2(value: Decimal) -> Decimal:
    """Quantise to paise with ROUND_HALF_UP."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def q3(value: Decimal) -> Decimal:
    """Quantise a quantity to 3 dp with ROUND_HALF_UP."""
    return value.quantize(QTY_STEP, rounding=ROUND_HALF_UP)


def format_inr(value: Decimal) -> str:
    """Format a Decimal in Indian digit grouping, e.g. ``1,23,456.00``."""
    v = q2(value)
    sign = "-" if v < 0 else ""
    integer, _, frac = f"{abs(v):.2f}".partition(".")
    if len(integer) > 3:
        head, tail = integer[:-3], integer[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        integer = ",".join([*groups, tail])
    return f"{sign}{integer}.{frac}"
