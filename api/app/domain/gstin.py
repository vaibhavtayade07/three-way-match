"""GSTIN, PAN and IFSC validation, including the official GSTIN mod-36 check digit."""

from __future__ import annotations

import re

GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")

_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_check_char(first14: str) -> str:
    """Compute the GSTIN check character for the first 14 characters (mod-36 Luhn variant)."""
    if len(first14) != 14:
        raise ValueError("need exactly 14 characters")
    total = 0
    for index, char in enumerate(first14.upper()):
        code = _CHARSET.index(char)
        product = code * (2 if index % 2 else 1)
        total += product // 36 + product % 36
    return _CHARSET[(36 - total % 36) % 36]


def is_valid_gstin_format(gstin: str) -> bool:
    """True if the GSTIN matches the structural pattern (ignores the check digit)."""
    return bool(GSTIN_RE.match(gstin or ""))


def is_valid_gstin(gstin: str) -> bool:
    """True if the GSTIN has a valid structure, a valid state code and a correct check digit."""
    if not is_valid_gstin_format(gstin):
        return False
    state = int(gstin[:2])
    if not 1 <= state <= 38 and state != 97 and state != 99:
        return False
    return gstin_check_char(gstin[:14]) == gstin[14]


def state_code(gstin: str) -> str:
    """Return the 2-digit state code of a GSTIN."""
    return gstin[:2]


def pan_from_gstin(gstin: str) -> str:
    """Return the PAN embedded in a GSTIN (characters 3–12)."""
    return gstin[2:12]


def is_valid_pan(pan: str) -> bool:
    """True if the PAN matches the official pattern."""
    return bool(PAN_RE.match(pan or ""))


def is_valid_ifsc(ifsc: str) -> bool:
    """True if the IFSC matches the official pattern."""
    return bool(IFSC_RE.match(ifsc or ""))
