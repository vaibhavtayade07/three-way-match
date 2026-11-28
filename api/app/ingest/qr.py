"""Find and decode QR codes on PDF pages (pypdfium2 render → zxing-cpp)."""

from __future__ import annotations


def decode_qr_texts(pdf_bytes: bytes, scale: float = 3.0, max_pages: int = 2) -> list[str]:
    """Return the text of every QR code found on the first ``max_pages`` pages."""
    import pypdfium2 as pdfium
    import zxingcpp

    found: list[str] = []
    pdf = pdfium.PdfDocument(pdf_bytes)
    try:
        for index in range(min(len(pdf), max_pages)):
            page = pdf[index]
            image = page.render(scale=scale).to_pil()
            for result in zxingcpp.read_barcodes(image):
                if result.format == zxingcpp.BarcodeFormat.QRCode and result.text:
                    found.append(result.text)
            page.close()
    finally:
        pdf.close()
    return found
