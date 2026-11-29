"""Find and decode QR codes on PDF pages (pypdfium2 render → zxing-cpp)."""

from __future__ import annotations

import threading

# PDFium is not thread-safe: concurrent use from the case worker pool segfaults the process.
_PDFIUM_LOCK = threading.Lock()


def decode_qr_texts(pdf_bytes: bytes, scale: float = 3.0, max_pages: int = 2) -> list[str]:
    """Return the text of every QR code found on the first ``max_pages`` pages."""
    import pypdfium2 as pdfium
    import zxingcpp

    images = []
    with _PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(pdf_bytes)
        try:
            for index in range(min(len(pdf), max_pages)):
                page = pdf[index]
                images.append(page.render(scale=scale).to_pil())
                page.close()
        finally:
            pdf.close()
    return [
        result.text
        for image in images
        for result in zxingcpp.read_barcodes(image)
        if result.format == zxingcpp.BarcodeFormat.QRCode and result.text
    ]
