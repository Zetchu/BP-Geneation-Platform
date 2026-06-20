"""
Investor Storage REST endpoints.

  GET    /investors/{id}/storage              — list files (filterable by kind)
  POST   /investors/{id}/storage              — upload a file (multipart)
  GET    /investors/{id}/storage/{file_id}/download
  PATCH  /investors/{id}/storage/{file_id}    — manually set kind
  DELETE /investors/{id}/storage/{file_id}
  POST   /investors/{id}/storage/{file_id}/classify  — re-run classifier
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.core.auth_dependencies import CurrentUser, current_user
from app.services.doc_classifier_service import classify_file, schedule_classify
from app.services.investor_storage_service import (
    VALID_KINDS,
    get_investor_storage_service,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/investors", tags=["Investor Storage"])


def _check_access(user: CurrentUser, investor_id: str) -> None:
    """Investor can only access their own storage. Admin can access any."""
    if user.is_admin:
        return
    if user.is_investor and user.profile_id == investor_id:
        return
    raise HTTPException(403, "Not authorised for this investor's storage")


@router.get("/{investor_id}/storage")
async def list_storage_files(
    investor_id: str,
    kind: Optional[str] = None,
    user: CurrentUser = Depends(current_user),
):
    _check_access(user, investor_id)
    svc = get_investor_storage_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    if kind and kind not in VALID_KINDS:
        raise HTTPException(400, f"Invalid kind '{kind}'")
    files = await svc.list_files(investor_id, kind=kind)
    return {"investor_id": investor_id, "count": len(files), "files": files}


@router.post(
    "/{investor_id}/storage",
    status_code=status.HTTP_201_CREATED,
)
async def upload_storage_file(
    investor_id: str,
    file: UploadFile = File(...),
    kind: str = Form("unclassified"),
    user: CurrentUser = Depends(current_user),
):
    _check_access(user, investor_id)
    svc = get_investor_storage_service()
    if not svc.is_available():
        raise HTTPException(503, "Neo4j unavailable")
    content = await file.read()
    try:
        rec = await svc.upload_file(
            investor_id=investor_id,
            filename=file.filename or "untitled",
            binary_content=content,
            kind=kind,
            source="user_upload",
            created_by=user.email or user.id,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        logger.error(f"upload failed: {e}")
        raise HTTPException(500, "Upload failed")

    # Fire-and-forget classification (only if user didn't pre-set the kind)
    if kind == "unclassified":
        schedule_classify(investor_id, rec["id"])
    return rec


@router.get("/{investor_id}/storage/{file_id}/download")
async def download_storage_file(
    investor_id: str,
    file_id: str,
    user: CurrentUser = Depends(current_user),
):
    _check_access(user, investor_id)
    svc = get_investor_storage_service()
    meta = await svc.get_file(investor_id, file_id)
    if not meta:
        raise HTTPException(404, "File not found")
    sp = meta.get("storage_path")
    if not sp:
        raise HTTPException(404, "File has no storage path")
    return FileResponse(
        path=sp,
        filename=meta.get("name") or "download",
        media_type="application/octet-stream",
    )


class KindUpdate(BaseModel):
    kind: str


@router.patch("/{investor_id}/storage/{file_id}")
async def set_storage_file_kind(
    investor_id: str,
    file_id: str,
    payload: KindUpdate,
    user: CurrentUser = Depends(current_user),
):
    _check_access(user, investor_id)
    if payload.kind not in VALID_KINDS:
        raise HTTPException(400, f"Invalid kind '{payload.kind}'")
    svc = get_investor_storage_service()
    ok = await svc.set_kind(
        investor_id, file_id,
        kind=payload.kind, manual=True,
        confidence=1.0, rationale="set manually by user",
    )
    if not ok:
        raise HTTPException(404, "File not found")
    return {"ok": True, "kind": payload.kind}


@router.delete(
    "/{investor_id}/storage/{file_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_storage_file(
    investor_id: str,
    file_id: str,
    user: CurrentUser = Depends(current_user),
):
    _check_access(user, investor_id)
    svc = get_investor_storage_service()
    ok = await svc.delete_file(investor_id, file_id)
    if not ok:
        raise HTTPException(404, "File not found")
    return None


@router.post("/{investor_id}/storage/{file_id}/classify")
async def reclassify_storage_file(
    investor_id: str,
    file_id: str,
    user: CurrentUser = Depends(current_user),
):
    _check_access(user, investor_id)
    decision = await classify_file(investor_id, file_id)
    return decision
