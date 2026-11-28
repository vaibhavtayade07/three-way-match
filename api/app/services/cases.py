"""Persistence of case progress and artifacts (ap schema). Never touches erp tables."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select

from app.db.models import (
    Case,
    ExceptionRow,
    ExtractedInvoiceRow,
    HumanActionRow,
    InvoiceFile,
    InvoiceLineAllocation,
    MatchResultRow,
    User,
    WriteupRow,
)
from app.db.session import session_scope
from app.domain.exceptions import worst_severity
from app.schemas.models import (
    Decision,
    ExecutionResult,
    ExtractedInvoice,
    HumanAction,
    MatchResult,
    Writeup,
)

TERMINAL = ("posted", "rejected", "observed", "failed")


def _uuid(value: str | uuid.UUID) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


class CaseStore:
    def create(
        self,
        invoice_file_id: str,
        user_id: str,
        autonomy_level: str,
        policy_hash: str,
        duplicate_file: bool,
    ) -> str:
        with session_scope() as s:
            case = Case(
                invoice_file_id=_uuid(invoice_file_id),
                created_by=_uuid(user_id),
                autonomy_level_at_run=autonomy_level,
                policy_version_hash=policy_hash,
                duplicate_file=duplicate_file,
                status="received",
            )
            s.add(case)
            s.flush()
            return str(case.id)

    def get(self, case_id: str) -> Case | None:
        with session_scope() as s:
            return s.get(Case, _uuid(case_id))

    def file_for(self, case_id: str) -> InvoiceFile:
        with session_scope() as s:
            case = s.get(Case, _uuid(case_id))
            assert case is not None
            f = s.get(InvoiceFile, case.invoice_file_id)
            assert f is not None
            return f

    def set_status(self, case_id: str, status: str, **fields: Any) -> None:
        with session_scope() as s:
            case = s.get(Case, _uuid(case_id))
            if case is None:
                return
            case.status = status
            for k, v in fields.items():
                setattr(case, k, v)
            if status in TERMINAL and case.closed_at is None:
                case.closed_at = datetime.now(UTC)

    def save_extracted(
        self, case_id: str, extracted: ExtractedInvoice | None, boxes: dict[str, Any]
    ) -> None:
        with session_scope() as s:
            cid = _uuid(case_id)
            row = s.get(ExtractedInvoiceRow, cid)
            data = extracted.model_dump(mode="json") if extracted else {}
            if row is None:
                s.add(ExtractedInvoiceRow(case_id=cid, data=data, boxes=boxes))
            else:
                row.data, row.boxes = data, boxes
            case = s.get(Case, cid)
            if case is not None and extracted is not None:
                case.grand_total = extracted.grand_total
                case.invoice_number = extracted.invoice_number
                case.invoice_date = extracted.invoice_date

    def save_match(self, case_id: str, match: MatchResult) -> None:
        with session_scope() as s:
            cid = _uuid(case_id)
            row = s.get(MatchResultRow, cid)
            data = match.model_dump(mode="json")
            if row is None:
                s.add(MatchResultRow(case_id=cid, data=data))
            else:
                row.data = data
            s.execute(delete(ExceptionRow).where(ExceptionRow.case_id == cid))
            for e in match.exceptions:
                s.add(
                    ExceptionRow(
                        case_id=cid,
                        code=e.code.value,
                        severity=e.severity,
                        line_no=e.line_no,
                        message=e.message,
                        details=_json(e.details),
                    )
                )
            case = s.get(Case, cid)
            if case is not None:
                case.vendor_id = _uuid(match.vendor_id) if match.vendor_id else None
                case.max_severity = worst_severity(match.exceptions)

    def save_decision(self, case_id: str, decision: Decision) -> None:
        with session_scope() as s:
            case = s.get(Case, _uuid(case_id))
            if case is not None:
                case.decision = decision.outcome.value
                case.decision_json = decision.model_dump(mode="json")
                case.decided_at = datetime.now(UTC)
                case.waiting_reason = None if decision.auto_execute else decision.reason

    def save_writeup(self, case_id: str, writeup: Writeup) -> None:
        with session_scope() as s:
            cid = _uuid(case_id)
            row = s.get(WriteupRow, cid)
            if row is None:
                row = WriteupRow(case_id=cid, summary="", generated_by="mock")
                s.add(row)
            row.summary = writeup.summary
            row.email_draft = writeup.email_draft
            row.explanations = writeup.exception_explanations
            row.generated_by = writeup.generated_by
            row.prompt_versions = writeup.prompt_versions

    def save_human_action(self, case_id: str, action: HumanAction) -> None:
        with session_scope() as s:
            user = s.execute(select(User).where(User.email == action.user_email)).scalar_one()
            s.add(
                HumanActionRow(
                    case_id=_uuid(case_id),
                    user_id=user.id,
                    action=action.action,
                    comment=action.comment,
                    edits=action.edits.model_dump(mode="json") if action.edits else None,
                )
            )

    def save_execution(
        self, case_id: str, execution: ExecutionResult, match: MatchResult | None
    ) -> None:
        with session_scope() as s:
            cid = _uuid(case_id)
            case = s.get(Case, cid)
            if case is not None:
                case.execution_json = execution.model_dump(mode="json")
            if execution.posted and not execution.already_posted and match is not None:
                s.execute(delete(InvoiceLineAllocation).where(InvoiceLineAllocation.case_id == cid))
                for lm in match.line_matches:
                    for a in lm.allocations:
                        s.add(
                            InvoiceLineAllocation(
                                case_id=cid,
                                invoice_line_no=lm.invoice_line_no,
                                po_number=a.po_number,
                                po_line_no=a.po_line_no,
                                grn_number=a.grn_number,
                                qty=a.qty,
                            )
                        )


def _json(value: Any) -> Any:
    from app.audit.log import _jsonable

    return _jsonable(value)
