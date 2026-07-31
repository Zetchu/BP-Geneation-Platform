"""
Data Room REST API.

Endpoints for managing the per-business-plan data room:
- Folders: create, rename, delete
- Files: upload, download, list, move, rename, delete, get content
"""

import os
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from app.api.guards import require_bp_owner
from app.services.data_room_service import get_data_room_service

logger = logging.getLogger(__name__)

# Every route is scoped to a {bp_id}; the router-level guard resolves the
# BP's owner and rejects anyone who isn't that entrepreneur or an admin.
router = APIRouter(
    prefix="/data-room",
    tags=["DataRoom"],
    dependencies=[Depends(require_bp_owner)],
)


# ─── Request models ─────────────────────────────────────────────

class FolderCreate(BaseModel):
    name: str
    parent_path: str = "/"
    created_by: str = "user"


class FolderRename(BaseModel):
    folder_path: str
    new_name: str


class FileMove(BaseModel):
    file_path: str
    new_parent_path: str


class FileRename(BaseModel):
    file_path: str
    new_name: str


class TextFileSave(BaseModel):
    filename: str
    content: str
    parent_path: str = "/"
    summary: Optional[str] = None
    created_by: str = "user"


# ─── List ───────────────────────────────────────────────────────

@router.get("/{bp_id}/list")
async def list_data_room(bp_id: str, folder_path: str = "/"):
    """List folders and files in a given path. Files include their summaries inline."""
    svc = get_data_room_service()
    try:
        return await svc.list_data_room(bp_id, folder_path)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{bp_id}/list-all")
async def list_all_files(bp_id: str):
    """List ALL files (flat) across the entire data room."""
    svc = get_data_room_service()
    return {"files": await svc.list_all_files(bp_id)}


# ─── Folders ────────────────────────────────────────────────────

@router.post("/{bp_id}/folders")
async def create_folder(bp_id: str, body: FolderCreate):
    svc = get_data_room_service()
    try:
        return await svc.create_folder(bp_id, body.name, body.parent_path, body.created_by)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Folder create failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{bp_id}/folders")
async def delete_folder(bp_id: str, folder_path: str):
    svc = get_data_room_service()
    try:
        return await svc.delete_folder(bp_id, folder_path)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/{bp_id}/folders/rename")
async def rename_folder(bp_id: str, body: FolderRename):
    svc = get_data_room_service()
    try:
        return await svc.rename_folder(bp_id, body.folder_path, body.new_name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ─── Files ──────────────────────────────────────────────────────

@router.post("/{bp_id}/upload")
async def upload_file(
    bp_id: str,
    file: UploadFile = File(...),
    parent_path: str = Form("/"),
    created_by: str = Form("user"),
):
    """Upload a binary file. Auto-generates summary."""
    svc = get_data_room_service()
    try:
        content = await file.read()
        return await svc.upload_file(
            bp_id=bp_id,
            filename=file.filename or "untitled",
            binary_content=content,
            parent_path=parent_path,
            created_by=created_by,
            source="user_upload",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Upload failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{bp_id}/save-text")
async def save_text_file(bp_id: str, body: TextFileSave):
    """Save a text/markdown file (no upload, just content)."""
    svc = get_data_room_service()
    try:
        return await svc.save_text_file(
            bp_id=bp_id,
            filename=body.filename,
            content=body.content,
            parent_path=body.parent_path,
            summary=body.summary,
            created_by=body.created_by,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{bp_id}/files")
async def delete_file(bp_id: str, file_path: str):
    svc = get_data_room_service()
    try:
        return await svc.delete_file(bp_id, file_path)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.patch("/{bp_id}/files/move")
async def move_file(bp_id: str, body: FileMove):
    svc = get_data_room_service()
    try:
        return await svc.move_file(bp_id, body.file_path, body.new_parent_path)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/{bp_id}/files/rename")
async def rename_file(bp_id: str, body: FileRename):
    svc = get_data_room_service()
    try:
        return await svc.rename_file(bp_id, body.file_path, body.new_name)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{bp_id}/download")
async def download_file(bp_id: str, file_path: str):
    """Download the binary file."""
    svc = get_data_room_service()
    meta = await svc.get_file_metadata(bp_id, file_path)
    if not meta:
        raise HTTPException(status_code=404, detail=f"File '{file_path}' not found")
    sp = meta.get("storage_path")
    if not sp or not os.path.exists(sp):
        raise HTTPException(status_code=404, detail="File missing on disk")
    return FileResponse(sp, filename=meta["name"])


@router.get("/{bp_id}/content")
async def read_content(bp_id: str, file_path: str):
    """Read full file content (text-extracted for binary)."""
    svc = get_data_room_service()
    try:
        return await svc.read_file_content(bp_id, file_path)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{bp_id}/metadata")
async def get_metadata(bp_id: str, file_path: str):
    """Get file metadata (incl. summary)."""
    svc = get_data_room_service()
    meta = await svc.get_file_metadata(bp_id, file_path)
    if not meta:
        raise HTTPException(status_code=404, detail=f"File '{file_path}' not found")
    # Don't expose internal storage_path to API consumers
    meta = dict(meta)
    meta.pop("storage_path", None)
    return meta
