"""Text extraction from text-based PDFs with pdfplumber."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Any

WordBox = dict[str, Any]  # page coordinates from pdfplumber (layout only, never money)


@dataclass
class PdfText:
    """Plain text plus word boxes (for highlighting extracted fields in the UI)."""

    text: str
    pages: int
    width: float = 0.0
    height: float = 0.0
    words: list[WordBox] = field(default_factory=list)


def extract_text(pdf_bytes: bytes) -> PdfText:
    """Extract text from every page. Raises ValueError if the PDF has no text layer."""
    import pdfplumber

    texts: list[str] = []
    words: list[WordBox] = []
    width = height = 0.0
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page_no, page in enumerate(pdf.pages):
            if page_no == 0:
                width, height = float(page.width), float(page.height)
            texts.append(page.extract_text() or "")
            for w in page.extract_words():
                words.append(
                    {
                        "page": page_no,
                        "text": w["text"],
                        "x0": float(w["x0"]),
                        "top": float(w["top"]),
                        "x1": float(w["x1"]),
                        "bottom": float(w["bottom"]),
                    }
                )
        pages = len(pdf.pages)
    text = "\n".join(texts).strip()
    if not text:
        raise ValueError("PDF has no text layer (scanned documents are out of scope)")
    return PdfText(text=text, pages=pages, width=width, height=height, words=words)


def find_boxes(words: list[WordBox], value: str) -> list[WordBox]:
    """Return word boxes whose text equals one of the tokens of ``value`` (first match each)."""
    tokens = [t for t in value.split() if t]
    if not tokens:
        return []
    for i, w in enumerate(words):
        if w["text"] == tokens[0] and all(
            i + k < len(words) and words[i + k]["text"] == tok for k, tok in enumerate(tokens)
        ):
            return words[i : i + len(tokens)]
    return []
