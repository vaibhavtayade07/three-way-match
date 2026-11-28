"""Invoice upload → case creation → graph run in the background."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile

from app.api.deps import CLERK_OR_OWNER, CurrentUser
from app.api.limits import limiter
from app.config import get_settings
from app.services.files import MAX_BYTES, InvalidUpload
from app.services.uploads import register_upload

router = APIRouter(tags=["invoices"])
MAX_BATCH = 50


async def _accept(request: Request, file: UploadFile, user: CurrentUser) -> dict[str, object]:
    data = await file.read(MAX_BYTES + 1)
    try:
        new = register_upload(
            data, file.filename or "invoice.pdf", file.content_type, user.email, get_settings()
        )
    except InvalidUpload as exc:
        raise HTTPException(413 if "10 MB" in str(exc) else 415, str(exc)) from exc
    runtime = request.app.state.runtime
    runtime.submit(
        runtime.runner.start, new.case_id, new.invoice_file_id, new.autonomy_level, new.policy_hash
    )
    return {
        "case_id": new.case_id,
        "filename": file.filename,
        "same_file_uploaded_before": new.duplicate_file,
        "autonomy_level": new.autonomy_level,
    }


@router.post("/invoices", status_code=202)
@limiter.limit("30/minute")
async def upload_invoice(
    request: Request, file: UploadFile, user: CurrentUser = Depends(CLERK_OR_OWNER)
) -> dict[str, object]:
    return await _accept(request, file, user)


@router.post("/invoices/batch", status_code=202)
@limiter.limit("10/minute")
async def upload_batch(
    request: Request, files: list[UploadFile], user: CurrentUser = Depends(CLERK_OR_OWNER)
) -> dict[str, object]:
    if not files:
        raise HTTPException(400, "No files")
    if len(files) > MAX_BATCH:
        raise HTTPException(400, f"At most {MAX_BATCH} files per batch")
    results: list[dict[str, object]] = []
    for f in files:
        try:
            results.append(await _accept(request, f, user))
        except HTTPException as exc:
            results.append({"filename": f.filename, "error": exc.detail})
    return {"items": results}
