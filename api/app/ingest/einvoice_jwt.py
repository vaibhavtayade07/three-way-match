"""Decode (and optionally verify) the signed JWT inside an Indian GST e-invoice QR."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import jwt

REQUIRED_KEYS = ("SellerGstin", "BuyerGstin", "DocNo", "DocDt", "TotInvVal", "ItemCnt", "Irn")


@dataclass(frozen=True)
class EInvoiceQr:
    seller_gstin: str
    buyer_gstin: str
    doc_no: str
    doc_type: str
    doc_date: date
    total_value: Decimal
    item_count: int
    main_hsn: str | None
    irn: str
    verified: bool


def _parse_date(value: str) -> date:
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised QR date {value!r}")


def decode_einvoice(token: str, public_key_path: str | None) -> EInvoiceQr | None:
    """Decode a QR token. Returns None if it is not an e-invoice JWT.

    If ``public_key_path`` points to a PEM file the RS256 signature is verified and a bad
    signature raises ``jwt.InvalidSignatureError``. Without a key the payload is decoded
    unverified and ``verified`` is False.
    """
    try:
        header = jwt.get_unverified_header(token)
    except jwt.DecodeError:
        return None
    verified = False
    if public_key_path and Path(public_key_path).exists():
        key = Path(public_key_path).read_bytes()
        claims: dict[str, Any] = jwt.decode(token, key, algorithms=[header.get("alg", "RS256")],
                                            options={"verify_aud": False})
        verified = True
    else:
        claims = jwt.decode(token, options={"verify_signature": False})
    data = claims.get("data", claims)
    if isinstance(data, str):
        data = json.loads(data)
    if not all(k in data for k in REQUIRED_KEYS):
        return None
    return EInvoiceQr(
        seller_gstin=str(data["SellerGstin"]),
        buyer_gstin=str(data["BuyerGstin"]),
        doc_no=str(data["DocNo"]),
        doc_type=str(data.get("DocTyp", "INV")),
        doc_date=_parse_date(str(data["DocDt"])),
        total_value=Decimal(str(data["TotInvVal"])),
        item_count=int(data["ItemCnt"]),
        main_hsn=str(data["MainHsnCode"]) if data.get("MainHsnCode") else None,
        irn=str(data["Irn"]),
        verified=verified,
    )
