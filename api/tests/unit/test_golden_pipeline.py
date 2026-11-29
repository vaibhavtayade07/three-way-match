"""Golden-set checks for the deterministic pipeline (M1/M2 acceptance)."""

import json
import sys
from pathlib import Path

import pytest

from app.ingest.einvoice_jwt import decode_einvoice
from app.ingest.pipeline import run_intake
from app.ingest.qr import decode_qr_texts
from app.ingest.template_parser import parse_known_template

REPO = Path(__file__).resolve().parents[3]
GOLDEN = REPO / "data" / "golden"
KEY = str(REPO / "data" / "keys" / "test_einvoice_public.pem")


def test_golden_set_has_spec_mix() -> None:
    manifest = json.loads((GOLDEN / "manifest.json").read_text())
    assert len(manifest) == 100
    counts: dict[str, int] = {}
    for m in manifest:
        counts[m["scenario"]] = counts.get(m["scenario"], 0) + 1
    assert counts["clean"] == 35 and counts["duplicate_invoice"] == 5
    assert len({m["layout"] for m in manifest}) == 4
    qr_share = sum(m["has_qr"] for m in manifest) / len(manifest)
    assert 0.45 <= qr_share <= 0.75
    seed = json.loads((GOLDEN / "erp_seed.json").read_text())
    assert len(seed["vendors"]) == 25 and len(seed["purchase_orders"]) == 120
    assert len({v["state_code"] for v in seed["vendors"]}) >= 6


def test_vendor_gstins_have_valid_checksums() -> None:
    from app.domain.gstin import is_valid_gstin

    seed = json.loads((GOLDEN / "erp_seed.json").read_text())
    assert all(is_valid_gstin(v["gstin"]) for v in seed["vendors"])


@pytest.mark.parametrize("stem", ["001_clean", "002_clean", "003_clean", "004_clean"])
def test_each_layout_parses_and_reconciles(stem: str) -> None:
    pdf = (GOLDEN / "invoices" / f"{stem}.pdf").read_bytes()
    out = run_intake(
        pdf, parse_known_template, lambda s: s, KEY, __import__("decimal").Decimal("0.85")
    )
    assert out.extracted is not None
    assert out.extracted.validation_issues == []
    truth = json.loads((GOLDEN / "invoices" / f"{stem}.truth.json").read_text())
    assert out.extracted.invoice_number == truth["expected_extracted"]["invoice_number"]
    assert str(out.extracted.grand_total) == truth["expected_extracted"]["grand_total"]


def test_qr_is_decoded_and_verified() -> None:
    manifest = json.loads((GOLDEN / "manifest.json").read_text())
    with_qr = next(m for m in manifest if m["has_qr"])
    tokens = decode_qr_texts((GOLDEN / "invoices" / with_qr["file"]).read_bytes())
    qr = decode_einvoice(tokens[0], KEY)
    assert qr is not None and qr.verified


def test_qr_decode_is_safe_across_worker_threads() -> None:
    """Regression: parallel PDFium use segfaulted the API when several invoices ran at once."""
    from concurrent.futures import ThreadPoolExecutor

    pdfs = [p.read_bytes() for p in sorted((GOLDEN / "invoices").glob("*.pdf"))[:12]]
    expected = [decode_qr_texts(b) for b in pdfs]
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(decode_qr_texts, pdfs)) == expected


def test_tampered_qr_signature_is_rejected(tmp_path: Path) -> None:
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = jwt.encode(
        {
            "data": json.dumps(
                {
                    "SellerGstin": "x",
                    "BuyerGstin": "y",
                    "DocNo": "1",
                    "DocDt": "01/01/2026",
                    "TotInvVal": "1",
                    "ItemCnt": 1,
                    "Irn": "z",
                }
            )
        },
        other,
        algorithm="RS256",
    )
    with pytest.raises(jwt.InvalidSignatureError):
        decode_einvoice(token, KEY)
    unverified = decode_einvoice(token, None)
    assert unverified is not None and not unverified.verified


def test_generator_is_reproducible(tmp_path: Path) -> None:
    """`make data` must regenerate an identical golden set from the seed."""
    sys.path.insert(0, str(REPO))
    from scripts import generate_data

    out = tmp_path / "golden"
    keys = REPO / "data" / "keys"
    gen = generate_data.Generator(42)
    gen.build()
    if not (keys / "test_einvoice_private.pem").exists():
        pytest.skip("private test key not present; truth files still compared below")
    generate_data.write_all(gen, out, keys)
    assert (out / "erp_seed.json").read_text() == (GOLDEN / "erp_seed.json").read_text()
    for truth in sorted((GOLDEN / "invoices").glob("*.truth.json")):
        assert (out / "invoices" / truth.name).read_text() == truth.read_text(), truth.name
    for pdf in sorted((GOLDEN / "invoices").glob("*.pdf"))[:10]:
        assert (out / "invoices" / pdf.name).read_bytes() == pdf.read_bytes(), pdf.name
