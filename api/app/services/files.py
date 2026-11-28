"""Invoice PDF storage on a local volume, keyed by sha256 (SPEC §12, §24)."""

from __future__ import annotations

import hashlib
from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024
PDF_MAGIC = b"%PDF-"


class InvalidUpload(ValueError):
    pass


def validate_pdf(data: bytes, content_type: str | None) -> None:
    """Size limit, MIME type and magic-byte check. Files are never executed."""
    if len(data) == 0:
        raise InvalidUpload("empty file")
    if len(data) > MAX_BYTES:
        raise InvalidUpload("file larger than 10 MB")
    if content_type not in (
        None,
        "",
        "application/pdf",
        "application/x-pdf",
        "application/octet-stream",
    ):
        raise InvalidUpload(f"unsupported content type {content_type}")
    if not data.startswith(PDF_MAGIC):
        raise InvalidUpload("not a PDF (magic bytes missing)")


class FileStore:
    def __init__(self, root: str) -> None:
        self.root = Path(root)

    def save(self, data: bytes) -> tuple[str, str]:
        """Write bytes under their sha256; returns (sha256, path). Idempotent."""
        digest = hashlib.sha256(data).hexdigest()
        path = self.root / digest[:2] / f"{digest}.pdf"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        return digest, str(path)

    def load(self, storage_path: str) -> bytes:
        return Path(storage_path).read_bytes()
