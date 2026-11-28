"""Normalisation helpers used for duplicate detection."""

from __future__ import annotations

import re

_SEPARATORS = re.compile(r"[\s/\-]+")
_TAIL_DIGITS = re.compile(r"^(.*?)(\d+)$")


def normalize_invoice_number(invoice_number: str) -> str:
    """Uppercase, strip spaces, ``/`` and ``-``, and drop leading zeros in the numeric tail.

    The numeric tail is the trailing digit run of the last separator-delimited segment.

    >>> normalize_invoice_number("inv/2025-00042")
    'INV202542'
    >>> normalize_invoice_number("INV 00042")
    'INV42'
    """
    parts = [p for p in _SEPARATORS.split((invoice_number or "").upper().strip()) if p]
    if not parts:
        return ""
    match = _TAIL_DIGITS.match(parts[-1])
    if match:
        prefix, digits = match.groups()
        parts[-1] = prefix + (digits.lstrip("0") or "0")
    return "".join(parts)
