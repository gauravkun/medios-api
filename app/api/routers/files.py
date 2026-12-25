"""File upload and owner-only / signed-link downloads."""

import uuid
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from app.api.deps import CurrentUser
from app.core.clock import iso
from app.core.config import APP_NAME
from app.core.database import db
from app.services.audit import log_audit
from app.services.encounter_lock import ensure_unlocked, hub_encounter
from app.services.signed_links import signed_link, user_from_signed_link
from app.services.storage import StorageError, get_object, put_object

router = APIRouter()


@router.post("/upload")
async def upload_file(
    user: CurrentUser,
    file: UploadFile = File(...),
    patient_id: Optional[str] = Query(None),
    encounter_id: Optional[str] = Query(None),
):
    await ensure_unlocked(user["user_id"], encounter_id)
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 15MB)")
    ext = (file.filename or "file").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else "bin"
    aid = str(uuid.uuid4())
    path = f"{APP_NAME}/uploads/{user['user_id']}/{aid}.{ext}"
    ct = file.content_type or "application/octet-stream"
    try:
        result = await run_in_threadpool(put_object, path, data, ct)
    except StorageError as ex:
        raise HTTPException(status_code=502, detail="Upload failed") from ex
    rec = {
        "id": aid,
        "owner_id": user["user_id"],
        "patient_id": patient_id,
        "encounter_id": encounter_id,
        "filename": file.filename,
        "content_type": ct,
        "size": result.get("size", len(data)),
        "storage_path": path,
        "deleted_at": None,
        "created_at": iso(),
    }
    await db.attachments.insert_one(dict(rec))
    await log_audit(user, "file_uploaded", patient_id)
    rec.pop("_id", None)
    return rec


async def _owned_attachment(aid: str, user_id: str) -> Optional[dict]:
    """A file is visible only if (a) the doctor uploaded it, (b) it is not deleted, and (c) any linked
    patient/encounter still belongs to that doctor. Every other case is the same None (no existence leak)."""
    att = await db.attachments.find_one({"id": aid, "owner_id": user_id, "deleted_at": None}, {"_id": 0})
    if att and att.get("patient_id"):
        if not await db.patients.find_one({"id": att["patient_id"], "owner_id": user_id}, {"_id": 1}):
            att = None
    if att and att.get("encounter_id"):
        linked = await db.encounters.find_one({"id": att["encounter_id"], "owner_id": user_id}, {"_id": 1})
        if not linked and not await hub_encounter(user_id, att["encounter_id"]):
            att = None
    return att


async def _file_response(aid: str, user: dict) -> Response:
    att = await _owned_attachment(aid, user["user_id"])
    if not att:
        raise HTTPException(status_code=404, detail="File not found")
    content, ctype = await run_in_threadpool(get_object, att["storage_path"])
    await log_audit(user, "file_downloaded", att.get("patient_id"))
    return Response(
        content=content,
        media_type=ctype,
        headers={"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"},
    )


@router.get("/files/{aid}")
async def get_file(aid: str, user: CurrentUser):
    """Owner-only download (Bearer header)."""
    return await _file_response(aid, user)


@router.post("/files/{aid}/link")
async def get_file_link(aid: str, user: CurrentUser):
    """Short-lived link to the file, so the client never puts the session token in a URL."""
    if not await _owned_attachment(aid, user["user_id"]):
        raise HTTPException(status_code=404, detail="File not found")
    return signed_link("file", f"files/{aid}", aid, user["user_id"])


@router.get("/signed/files/{aid}")
async def signed_file(
    aid: str,
    uid: Optional[str] = Query(None, max_length=64),
    exp: Optional[int] = Query(None),
    sig: Optional[str] = Query(None, max_length=64),
):
    user = await user_from_signed_link("file", aid, uid, exp, sig)
    return await _file_response(aid, user)
