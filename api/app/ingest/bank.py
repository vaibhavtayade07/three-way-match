"""Regex extraction of bank details from raw text, done BEFORE PII masking (SPEC §10).

The LLM never sees these values; they are compared deterministically with the vendor
master by the BANK_DETAIL_CHANGE rule.
"""

from __future__ import annotations

import re

ACCOUNT_RE = re.compile(
    r"(?:A/c|Account|Acct)\.?\s*(?:No\.?|Number|#)?\s*[:\-]?\s*(\d{9,18})\b", re.IGNORECASE
)
IFSC_RE = re.compile(r"IFSC(?:\s*Code)?\s*[:\-]?\s*([A-Z]{4}0[A-Z0-9]{6})\b")


def extract_bank_details(text: str) -> tuple[str | None, str | None]:
    """Return (account_number, ifsc) found in the text, or None for each if absent."""
    acct = ACCOUNT_RE.search(text)
    ifsc = IFSC_RE.search(text)
    return (acct.group(1) if acct else None, ifsc.group(1) if ifsc else None)
