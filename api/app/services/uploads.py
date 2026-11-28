"""Register an uploaded PDF and create its case (shared by the API and tests)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select

from app.audit.log import append_event
from app.config import Settings
from app.db.models import AgentProfile, Case, InvoiceFile, User
from app.db.session import session_scope
from app.domain.policy import parse_policy
from app.services.files import FileStore, validate_pdf


@dataclass(frozen=True)
class NewCase:
    case_id: str
    invoice_file_id: str
    autonomy_level: str
    policy_hash: str
    duplicate_file: bool


def register_upload(
    data: bytes, filename: str, content_type: str | None, user_email: str, settings: Settings
) -> NewCase:
    validate_pdf(data, content_type)
    sha, path = FileStore(settings.invoice_storage_path).save(data)
    _, policy_hash = parse_policy(Path(settings.policy_path).read_text(encoding="utf-8"))
    with session_scope() as s:
        user = s.execute(select(User).where(User.email == user_email)).scalar_one()
        profile = s.get(AgentProfile, 1)
        level = profile.autonomy_level if profile else settings.default_autonomy_level
        file_row = s.execute(
            select(InvoiceFile).where(InvoiceFile.sha256 == sha)
        ).scalar_one_or_none()
        duplicate = file_row is not None
        if file_row is None:
            file_row = InvoiceFile(
                sha256=sha,
                filename=Path(filename).name[:255],
                storage_path=path,
                size_bytes=len(data),
                uploaded_by=user.id,
            )
            s.add(file_row)
            s.flush()
        case = Case(
            invoice_file_id=file_row.id,
            created_by=user.id,
            autonomy_level_at_run=level,
            policy_version_hash=policy_hash,
            duplicate_file=duplicate,
            status="received",
        )
        s.add(case)
        s.flush()
        append_event(
            s,
            "invoice.uploaded",
            user_email,
            case.id,
            {
                "filename": file_row.filename,
                "sha256": sha,
                "size_bytes": len(data),
                "same_file_uploaded_before": duplicate,
                "autonomy_level": level,
                "policy_hash": policy_hash,
            },
        )
        return NewCase(str(case.id), str(file_row.id), level, policy_hash, duplicate)
