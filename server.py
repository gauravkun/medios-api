from fastapi import FastAPI, APIRouter, Depends, HTTPException, Header, UploadFile, File, Query
from fastapi.responses import Response
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from motor.motor_asyncio import AsyncIOMotorClient
import os
import io
import uuid
import base64
import logging
import asyncio
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Any, Dict

import httpx
import requests
from contextlib import asynccontextmanager

from pydantic import BaseModel

from seed_data import get_complaint_docs, get_form_schemas, FORM_SCHEMAS, DEPARTMENTS, ENCOUNTER_TYPES
import cardio_data
import clinical
from clinical import runtime_config, signed_urls
from clinical.encounter_update import EncounterUpdate
import json as _json

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("medios")

mongo_url = os.environ["MONGO_URL"]
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ["DB_NAME"]]

EMERGENT_LLM_KEY = os.environ.get("EMERGENT_LLM_KEY")
EMERGENT_AUTH_BASE = "https://demobackend.emergentagent.com/auth/v1/env"

# Admin whitelist comes ONLY from configuration (ADMIN_EMAILS env var, comma-separated).
# Whitelisted emails get role=admin on login and can open the admin dashboard.
ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}
if not ADMIN_EMAILS:
    logger.warning("ADMIN_EMAILS not configured — only users with role=admin have admin access")


def is_admin(user: dict) -> bool:
    return (user.get("role") or "").lower() == "admin" or (user.get("email") or "").lower() in ADMIN_EMAILS


# ---- Object storage ----
STORAGE_BASE = (os.environ.get("INTEGRATION_PROXY_URL") or "").strip() or "https://integrations.emergentagent.com"
STORAGE_URL = STORAGE_BASE.rstrip("/") + "/objstore/api/v1/storage"
APP_NAME = "medios"
_storage_key = None


def init_storage():
    global _storage_key
    if _storage_key:
        return _storage_key
    resp = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_LLM_KEY}, timeout=30)
    resp.raise_for_status()
    _storage_key = resp.json()["storage_key"]
    return _storage_key


def put_object(path: str, data: bytes, content_type: str) -> dict:
    key = init_storage()
    resp = requests.put(
        f"{STORAGE_URL}/objects/{path}",
        headers={"X-Storage-Key": key, "Content-Type": content_type},
        data=data,
        timeout=120,
    )
    resp.raise_for_status()
    return resp.json()


def get_object(path: str):
    key = init_storage()
    resp = requests.get(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": key}, timeout=60)
    resp.raise_for_status()
    return resp.content, resp.headers.get("Content-Type", "application/octet-stream")


@asynccontextmanager
async def lifespan(_app):
    """Replaces the deprecated @app.on_event hooks; startup()/shutdown() are defined further down."""
    await startup()
    try:
        yield
    finally:
        await shutdown()


app = FastAPI(title="MediOS API", lifespan=lifespan)
api = APIRouter(prefix="/api")


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt=None):
    return (dt or now_utc()).isoformat()


# ============================ AUTH ==========================================


# Signed download links replace putting the session token in a URL (docs/specs/signed-urls.md, ADR-015).
SIGNED_URL_SECRET = runtime_config.signed_url_secret()  # raises at startup in production if unset
SIGNED_URL_TTL = runtime_config.signed_url_ttl()
ALLOW_QUERY_TOKEN = runtime_config.allow_query_token()  # deprecated `?token=` auth
SIGNED_LINK_INVALID = "This link has expired or is not valid. Please request a new one."


async def get_current_user(authorization: Optional[str] = Header(None), token: Optional[str] = Query(None)) -> dict:
    bearer = None
    if authorization and authorization.lower().startswith("bearer "):
        bearer = authorization.split(" ", 1)[1].strip()
    if not bearer and token and ALLOW_QUERY_TOKEN:
        logger.warning("deprecated ?token= auth used; switch the client to signed links")  # never log the token
        bearer = token
    if not bearer:
        raise HTTPException(status_code=401, detail="Not authenticated")
    session = await db.user_sessions.find_one({"session_token": bearer}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=401, detail="Invalid session")
    exp = session.get("expires_at")
    if isinstance(exp, str):
        exp = datetime.fromisoformat(exp)
    if exp and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp and exp < now_utc():
        raise HTTPException(status_code=401, detail="Session expired")
    user = await db.users.find_one({"user_id": session["user_id"]}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


class SessionBody(BaseModel):
    session_id: str


@api.post("/auth/session")
async def auth_session(body: SessionBody):
    async with httpx.AsyncClient(timeout=30) as hc:
        r = await hc.get(f"{EMERGENT_AUTH_BASE}/oauth/session-data", headers={"X-Session-ID": body.session_id})
    if r.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid session_id")
    data = r.json()
    email = data.get("email")
    existing = await db.users.find_one({"email": email}, {"_id": 0})
    if existing:
        user_id = existing["user_id"]
    else:
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        await db.users.insert_one(
            {
                "user_id": user_id,
                "email": email,
                "name": data.get("name"),
                "picture": data.get("picture"),
                "onboarded": False,
                "profile": {
                    "specialization": None,
                    "registration_number": None,
                    "clinic": None,
                    "documentation_style": "Formal",
                },
                "role": "Doctor",
                "plan": "FREE",
                "created_at": iso(),
            }
        )
    # Grant admin to whitelisted beta emails (idempotent).
    if (email or "").lower() in ADMIN_EMAILS:
        await db.users.update_one({"user_id": user_id}, {"$set": {"role": "admin"}})
    session_token = data.get("session_token")
    await db.user_sessions.insert_one(
        {
            "session_token": session_token,
            "user_id": user_id,
            "created_at": iso(),
            "expires_at": now_utc() + timedelta(days=7),
        }
    )
    user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    return {"session_token": session_token, "user": user}


@api.get("/auth/me")
async def auth_me(user: dict = Depends(get_current_user)):
    return {**user, "is_admin": is_admin(user)}


@api.post("/auth/logout")
async def auth_logout(user: dict = Depends(get_current_user), authorization: Optional[str] = Header(None)):
    if authorization and authorization.lower().startswith("bearer "):
        tok = authorization.split(" ", 1)[1].strip()
        await db.user_sessions.delete_one({"session_token": tok})
    return {"ok": True}


class ProfileBody(BaseModel):
    name: Optional[str] = None
    specialization: Optional[str] = None
    registration_number: Optional[str] = None
    clinic: Optional[str] = None
    documentation_style: Optional[str] = None
    onboarded: Optional[bool] = None


@api.patch("/profile")
async def update_profile(body: ProfileBody, user: dict = Depends(get_current_user)):
    updates = {}
    if body.name is not None:
        updates["name"] = body.name
    for f in ["specialization", "registration_number", "clinic", "documentation_style"]:
        val = getattr(body, f)
        if val is not None:
            updates[f"profile.{f}"] = val
    if body.onboarded is not None:
        updates["onboarded"] = body.onboarded
    updates["updated_at"] = iso()
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": updates})
    return await db.users.find_one({"user_id": user["user_id"]}, {"_id": 0})


# ============================ META ==========================================


@api.get("/health")
async def health():
    """Unauthenticated liveness probe for containers/load balancers. No DB access, no data."""
    return {"status": "ok"}


@api.get("/meta")
async def get_meta(user: dict = Depends(get_current_user)):
    return {"departments": DEPARTMENTS, "encounter_types": ENCOUNTER_TYPES}


@api.get("/form-schemas")
async def form_schemas(user: dict = Depends(get_current_user)):
    return get_form_schemas()


# ============================ CARDIOVASCULAR ENGINE =========================


@api.get("/cardio/presentations")
async def cardio_presentations(user: dict = Depends(get_current_user)):
    return cardio_data.list_presentations()


@api.get("/cardio/schema/{pid}")
async def cardio_schema(pid: str, user: dict = Depends(get_current_user)):
    s = cardio_data.get_presentation_schema(pid)
    if not s:
        raise HTTPException(status_code=404, detail="Unknown presentation")
    return s


def _parse_json(raw: str):
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[1] if "\n" in text else text
    try:
        return _json.loads(text)
    except Exception:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                return _json.loads(text[start : end + 1])
            except Exception:
                return None
    return None


class EcgAnalyzeBody(BaseModel):
    attachment_id: str
    encounter_id: Optional[str] = None
    patient_id: str


@api.post("/ecg/analyze")
async def ecg_analyze(body: EcgAnalyzeBody, user: dict = Depends(get_current_user)):
    att = await db.attachments.find_one({"id": body.attachment_id, "owner_id": user["user_id"]}, {"_id": 0})
    if not att:
        raise HTTPException(status_code=404, detail="ECG attachment not found")
    if not att.get("content_type", "").startswith("image/"):
        raise HTTPException(
            status_code=400, detail="ECG analysis supports image uploads (JPG/PNG). Convert PDF pages to images."
        )
    content, _ = await run_in_threadpool(get_object, att["storage_path"])
    b64 = base64.b64encode(content).decode()
    await check_and_increment_usage(user, "ecg_analysis", enforce=False)

    async def _one_pass():
        raw = await ai_generate(cardio_data.ECG_SYSTEM, cardio_data.ECG_USER, image_b64=b64, temperature=0)
        return _parse_json(raw)

    # Multi-pass consensus: a general vision model is unstable read-to-read, so run it
    # 3× concurrently and merge (majority-vote rhythm, union ST-elevation leads, flag disagreement).
    results = await asyncio.gather(*[_one_pass() for _ in range(3)], return_exceptions=True)
    good = [r for r in results if isinstance(r, dict) and r]
    parsed, consensus = cardio_data.merge_ecg_passes(good)
    if not parsed:
        parsed = {
            "quality": {"grade": "NON_DIAGNOSTIC", "issues": ["Could not parse analysis"]},
            "rapid_read": "ECG could not be analyzed reliably from the uploaded image.",
            "confidence": "LOW",
            "limitations": ["Automated analysis failed"],
            "urgent_flags": [],
        }
        consensus = {"passes": 0, "disagreement": False}
    parsed = cardio_data.enforce_ischemia_safety(parsed)
    eid = str(uuid.uuid4())
    study = {
        "id": eid,
        "owner_id": user["user_id"],
        "patient_id": body.patient_id,
        "encounter_id": body.encounter_id,
        "attachment_id": body.attachment_id,
        "ai_interpretation": parsed,
        "consensus": consensus,
        "suggested_history": cardio_data.suggested_history_from_ecg(parsed),
        "clinician_interpretation": None,
        "clinician_structured": None,
        "review_status": "CLINICIAN_REVIEW_PENDING",
        "model": "claude-sonnet-4-6",
        "analysis_version": "2.0-consensus",
        "provenance": {
            "generated_by": "AI_ECG_ANALYSIS",
            "model": "claude-sonnet-4-6",
            "passes": consensus.get("passes", 0),
        },
        "deleted_at": None,
        "created_at": iso(),
        "updated_at": iso(),
    }
    await db.ecg_studies.insert_one(dict(study))
    await log_audit(user, "ecg_analyzed", body.patient_id)
    study.pop("_id", None)
    return study


@api.get("/ecg")
async def ecg_list(user: dict = Depends(get_current_user), patient_id: Optional[str] = None):
    q: Dict[str, Any] = {"owner_id": user["user_id"], "deleted_at": None}
    if patient_id:
        q["patient_id"] = patient_id
    return await db.ecg_studies.find(q, {"_id": 0}).sort("created_at", -1).to_list(200)


@api.get("/ecg/{eid}")
async def ecg_get(eid: str, user: dict = Depends(get_current_user)):
    s = await db.ecg_studies.find_one({"id": eid, "owner_id": user["user_id"]}, {"_id": 0})
    if not s:
        raise HTTPException(status_code=404, detail="ECG not found")
    await log_audit(user, "ecg_viewed", s.get("patient_id"))
    return s


@api.post("/ecg/{eid}/compare")
async def ecg_compare(eid: str, user: dict = Depends(get_current_user)):
    cur = await db.ecg_studies.find_one({"id": eid, "owner_id": user["user_id"]}, {"_id": 0})
    if not cur:
        raise HTTPException(status_code=404, detail="ECG not found")
    prev = await db.ecg_studies.find_one(
        {
            "owner_id": user["user_id"],
            "patient_id": cur["patient_id"],
            "deleted_at": None,
            "created_at": {"$lt": cur["created_at"]},
        },
        {"_id": 0},
        sort=[("created_at", -1)],
    )
    if not prev:
        return {"available": False}
    import json as jj

    prompt = (
        f"PREVIOUS ECG ({prev.get('created_at', '')[:16]}):\n{jj.dumps(prev.get('ai_interpretation') or {})}\n\n"
        f"CURRENT ECG ({cur.get('created_at', '')[:16]}):\n{jj.dumps(cur.get('ai_interpretation') or {})}"
    )
    raw = await ai_generate(cardio_data.ECG_COMPARE_SYSTEM, prompt, temperature=0)
    parsed = _parse_json(raw) or {"changes": [], "summary": "Comparison could not be generated reliably."}
    parsed["available"] = True
    parsed["previous_date"] = prev.get("created_at")
    await db.ecg_studies.update_one({"id": eid}, {"$set": {"comparison": parsed, "updated_at": iso()}})
    await log_audit(user, "ecg_compared", cur.get("patient_id"))
    return parsed


class EcgReviewBody(BaseModel):
    clinician_interpretation: str
    review_status: str  # CLINICIAN_CONFIRMED | CLINICIAN_EDITED | CLINICIAN_REJECTED


@api.patch("/ecg/{eid}/review")
async def ecg_review(eid: str, body: EcgReviewBody, user: dict = Depends(get_current_user)):
    s = await db.ecg_studies.find_one({"id": eid, "owner_id": user["user_id"]}, {"_id": 0})
    if not s:
        raise HTTPException(status_code=404, detail="ECG not found")
    await db.ecg_studies.update_one(
        {"id": eid},
        {
            "$set": {
                "clinician_interpretation": body.clinician_interpretation,
                "review_status": body.review_status,
                "reviewed_by": user.get("name"),
                "reviewed_at": iso(),
                "updated_at": iso(),
            }
        },
    )
    await log_audit(user, "ecg_reviewed", s.get("patient_id"))
    return await db.ecg_studies.find_one({"id": eid}, {"_id": 0})


class EcgStructuredBody(BaseModel):
    rate_bpm: Optional[float] = None
    rhythm: Optional[str] = None
    regularity: Optional[str] = None
    axis: Optional[str] = None
    pr_ms: Optional[float] = None
    qrs_ms: Optional[float] = None
    qtc_ms: Optional[float] = None
    st_grid: Optional[Dict[str, str]] = None  # {lead: "STE"|"STD"|"TINV"|"ISO"}
    conduction: Optional[str] = None
    impression: Optional[str] = None


@api.patch("/ecg/{eid}/structured")
async def ecg_structured(eid: str, body: EcgStructuredBody, user: dict = Depends(get_current_user)):
    s = await db.ecg_studies.find_one({"id": eid, "owner_id": user["user_id"]}, {"_id": 0})
    if not s:
        raise HTTPException(status_code=404, detail="ECG not found")
    data = body.dict(exclude_none=True)
    note = cardio_data.render_structured_ecg_note(data)
    await db.ecg_studies.update_one(
        {"id": eid},
        {
            "$set": {
                "clinician_structured": data,
                "clinician_interpretation": note,
                "review_status": "CLINICIAN_CONFIRMED",
                "reviewed_by": user.get("name"),
                "reviewed_at": iso(),
                "updated_at": iso(),
            }
        },
    )
    await log_audit(user, "ecg_structured_entered", s.get("patient_id"))
    return await db.ecg_studies.find_one({"id": eid}, {"_id": 0})


# ============================ COMPLAINTS ====================================


@api.get("/complaints")
async def list_complaints(
    user: dict = Depends(get_current_user), search: Optional[str] = None, department: Optional[str] = None
):
    q: Dict[str, Any] = {"active": True, "$or": [{"owner_id": None}, {"owner_id": user["user_id"]}]}
    if department and department != "All":
        q["department"] = department
    if search:
        q["display_name"] = {"$regex": search, "$options": "i"}
    docs = await db.complaints.find(q, {"_id": 0}).sort("sort_order", 1).to_list(1000)
    return docs


class FavouriteBody(BaseModel):
    complaint_id: str


@api.get("/complaints/favourites")
async def get_favourite_complaints(user: dict = Depends(get_current_user)):
    rec = await db.user_prefs.find_one({"user_id": user["user_id"]}, {"_id": 0})
    return {"complaint_ids": (rec or {}).get("favourite_complaints", [])}


@api.post("/complaints/favourites")
async def toggle_favourite_complaint(body: FavouriteBody, user: dict = Depends(get_current_user)):
    rec = await db.user_prefs.find_one({"user_id": user["user_id"]}, {"_id": 0})
    favs = (rec or {}).get("favourite_complaints", [])
    if body.complaint_id in favs:
        favs = [f for f in favs if f != body.complaint_id]
    else:
        favs = favs + [body.complaint_id]
    await db.user_prefs.update_one({"user_id": user["user_id"]}, {"$set": {"favourite_complaints": favs}}, upsert=True)
    return {"complaint_ids": favs}


class FavouriteOrderBody(BaseModel):
    complaint_ids: List[str]


@api.put("/complaints/favourites/order")
async def reorder_favourite_complaints(body: FavouriteOrderBody, user: dict = Depends(get_current_user)):
    rec = await db.user_prefs.find_one({"user_id": user["user_id"]}, {"_id": 0})
    current_list = (rec or {}).get("favourite_complaints", [])
    current = set(current_list)
    ordered: List[str] = []
    for cid in body.complaint_ids:
        if cid in current and cid not in ordered:
            ordered.append(cid)
    # append any pinned ids omitted from the payload, preserving their original order
    for cid in current_list:
        if cid not in ordered:
            ordered.append(cid)
    await db.user_prefs.update_one(
        {"user_id": user["user_id"]}, {"$set": {"favourite_complaints": ordered}}, upsert=True
    )
    return {"complaint_ids": ordered}


class CustomComplaintBody(BaseModel):
    display_name: str
    department: str = "General Medicine"
    category: str = "Custom"


@api.post("/complaints/custom")
async def create_custom_complaint(body: CustomComplaintBody, user: dict = Depends(get_current_user)):
    from seed_data import SCHEMAS

    cid = f"custom_{uuid.uuid4().hex[:10]}"
    doc = {
        "id": cid,
        "name": cid,
        "display_name": body.display_name,
        "department": body.department,
        "system": "General",
        "category": body.category,
        "description": "",
        "active": True,
        "sort_order": 9999,
        "is_custom": True,
        "owner_id": user["user_id"],
        "question_schema": SCHEMAS["generic"],
    }
    await db.complaints.insert_one(dict(doc))
    doc.pop("_id", None)
    return doc


# ============================ PATIENTS ======================================


class PatientBody(BaseModel):
    first_name: str
    middle_name: Optional[str] = None
    last_name: Optional[str] = None
    date_of_birth: Optional[str] = None
    age: Optional[int] = None
    sex: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    blood_group: Optional[str] = None
    allergies: Optional[List[str]] = None
    height: Optional[float] = None
    weight: Optional[float] = None
    emergency_contact: Optional[str] = None
    mrn: Optional[str] = None


@api.get("/patients")
async def list_patients(user: dict = Depends(get_current_user), search: Optional[str] = None):
    q: Dict[str, Any] = {"owner_id": user["user_id"], "deleted_at": None}
    if search:
        q["$or"] = [
            {"first_name": {"$regex": search, "$options": "i"}},
            {"last_name": {"$regex": search, "$options": "i"}},
            {"mrn": {"$regex": search, "$options": "i"}},
            {"phone": {"$regex": search, "$options": "i"}},
            {"patient_number": {"$regex": search, "$options": "i"}},
        ]
    docs = await db.patients.find(q, {"_id": 0}).sort("created_at", -1).to_list(1000)
    return docs


@api.post("/patients")
async def create_patient(body: PatientBody, user: dict = Depends(get_current_user)):
    count = await db.patients.count_documents({"owner_id": user["user_id"]})
    pid = str(uuid.uuid4())
    doc = body.dict()
    doc.update(
        {
            "id": pid,
            "owner_id": user["user_id"],
            "patient_number": f"P{count + 1:05d}",
            "mrn": body.mrn or f"MRN{count + 1:06d}",
            "allergies": body.allergies or [],
            "deleted_at": None,
            "created_at": iso(),
            "updated_at": iso(),
        }
    )
    await db.patients.insert_one(dict(doc))
    await log_audit(user, "patient_created", pid)
    doc.pop("_id", None)
    return doc


@api.get("/patients/{pid}")
async def get_patient(pid: str, user: dict = Depends(get_current_user)):
    p = await db.patients.find_one({"id": pid, "owner_id": user["user_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")
    encounters = (
        await db.encounters.find({"patient_id": pid, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0})
        .sort("created_at", -1)
        .to_list(500)
    )
    documents = (
        await db.documents.find(
            {"patient_id": pid, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0, "content": 0}
        )
        .sort("created_at", -1)
        .to_list(500)
    )
    medications = (
        await db.patient_medications.find(
            {"patient_id": pid, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0}
        )
        .sort("created_at", -1)
        .to_list(500)
    )
    attachments = (
        await db.attachments.find({"patient_id": pid, "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0})
        .sort("created_at", -1)
        .to_list(500)
    )
    # Ischemia alert: any CONFIRMED ECG for this patient with active ST elevation.
    ischemia_alert = None
    conf_ecgs = (
        await db.ecg_studies.find(
            {
                "patient_id": pid,
                "owner_id": user["user_id"],
                "deleted_at": None,
                "review_status": {"$in": ["CLINICIAN_CONFIRMED", "CLINICIAN_EDITED"]},
            },
            {"_id": 0},
        )
        .sort("created_at", -1)
        .to_list(200)
    )
    for s in conf_ecgs:
        grid = (s.get("clinician_structured") or {}).get("st_grid") or {}
        ste = [l for l, v in grid.items() if v == "STE"]
        if ste:
            ordered = [l for l in cardio_data.ECG_LEADS if l in ste]
            ischemia_alert = {
                "ecg_id": s["id"],
                "leads": ordered,
                "territory": cardio_data._territory_of(ordered) or "ST elevation",
                "date": s.get("reviewed_at") or s.get("created_at"),
            }
            break
    await log_audit(user, "patient_viewed", pid)
    return {
        "patient": p,
        "encounters": encounters,
        "documents": documents,
        "medications": medications,
        "attachments": attachments,
        "ischemia_alert": ischemia_alert,
    }


@api.patch("/patients/{pid}")
async def update_patient(pid: str, body: PatientBody, user: dict = Depends(get_current_user)):
    p = await db.patients.find_one({"id": pid, "owner_id": user["user_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")
    updates = {k: v for k, v in body.dict().items() if v is not None}
    updates["updated_at"] = iso()
    await db.patients.update_one({"id": pid}, {"$set": updates})
    await log_audit(user, "patient_edited", pid)
    return await db.patients.find_one({"id": pid}, {"_id": 0})


# ============================ ENCOUNTERS ====================================


class EncounterBody(BaseModel):
    patient_id: str
    department: Optional[str] = "General Medicine"
    encounter_type: Optional[str] = "OPD"
    encounter_date: Optional[str] = None


@api.post("/encounters")
async def create_encounter(body: EncounterBody, user: dict = Depends(get_current_user)):
    p = await db.patients.find_one({"id": body.patient_id, "owner_id": user["user_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Patient not found")
    eid = str(uuid.uuid4())
    doc = {
        "id": eid,
        "owner_id": user["user_id"],
        "patient_id": body.patient_id,
        "department": body.department,
        "encounter_type": body.encounter_type,
        "encounter_date": body.encounter_date or iso(),
        "doctor_name": user.get("name"),
        "complaints": [],
        "history": {},
        "vitals": {},
        "examination": {},
        "specialty": {},
        "cardio": {},
        "investigations": [],
        "assessment": "",
        "plan": "",
        "status": "draft",
        "deleted_at": None,
        "created_at": iso(),
        "updated_at": iso(),
    }
    await db.encounters.insert_one(dict(doc))
    await log_audit(user, "encounter_created", body.patient_id)
    doc.pop("_id", None)
    return doc


@api.get("/encounters/{eid}")
async def get_encounter(eid: str, user: dict = Depends(get_current_user)):
    e = await db.encounters.find_one({"id": eid, "owner_id": user["user_id"]}, {"_id": 0})
    if not e:
        raise HTTPException(status_code=404, detail="Encounter not found")
    p = await db.patients.find_one({"id": e["patient_id"]}, {"_id": 0})
    return {"encounter": e, "patient": p}


@api.patch("/encounters/{eid}")
async def update_encounter(eid: str, body: EncounterUpdate, user: dict = Depends(get_current_user)):
    e = await db.encounters.find_one({"id": eid, "owner_id": user["user_id"]}, {"_id": 0})
    if not e:
        raise HTTPException(status_code=404, detail="Encounter not found")
    updates = body.changes()
    updates["updated_at"] = iso()
    await db.encounters.update_one({"id": eid}, {"$set": updates})
    return await db.encounters.find_one({"id": eid}, {"_id": 0})


# ============================ AI HELPERS ====================================


async def ai_generate(
    system_message: str, prompt: str, image_b64: Optional[str] = None, temperature: Optional[float] = None
) -> str:
    from emergentintegrations.llm.chat import LlmChat, UserMessage, ImageContent

    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY, session_id=f"medios-{uuid.uuid4().hex[:8]}", system_message=system_message
    ).with_model("anthropic", "claude-sonnet-4-6")
    if temperature is not None:
        chat = chat.with_params(temperature=temperature)
    kwargs = {"text": prompt}
    if image_b64:
        kwargs["file_contents"] = [ImageContent(image_base64=image_b64)]
    resp = await chat.send_message(UserMessage(**kwargs))
    return resp if isinstance(resp, str) else str(resp)


def _fmt_answer(field_id, value):
    if value is None or value == "" or value == []:
        return None
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict):
        if "value" in value and "unit" in value:
            return f"{value.get('value')} {value.get('unit')}"
        return ", ".join(f"{k}: {v}" for k, v in value.items() if v)
    return str(value)


def build_complaint_summary(complaint) -> str:
    lines = [f"Complaint: {complaint.get('display_name')}"]
    schema = complaint.get("question_schema") or {}
    answers = complaint.get("answers") or {}
    label_map = {}
    for sec in schema.get("sections", []):
        for f in sec.get("fields", []):
            label_map[f["id"]] = f["label"]
    for fid, val in answers.items():
        formatted = _fmt_answer(fid, val)
        if formatted:
            lines.append(f"  - {label_map.get(fid, fid)}: {formatted}")
    return "\n".join(lines)


def render_form(schema, answers) -> str:
    """Render a structured form (history/exam/specialty) into labeled text lines."""
    if not answers:
        return ""
    label_map = {}
    for sec in schema.get("sections", []):
        for f in sec.get("fields", []):
            label_map[f["id"]] = f["label"]
    lines = []
    for fid, val in answers.items():
        formatted = _fmt_answer(fid, val)
        if formatted:
            lines.append(f"  - {label_map.get(fid, fid)}: {formatted}")
    return "\n".join(lines)


def build_structured_text(encounter, patient) -> str:
    parts = []
    p = patient or {}
    age = p.get("age") or "unknown age"
    parts.append(f"PATIENT: {p.get('first_name', '')} {p.get('last_name', '') or ''}, {age} years, {p.get('sex', '')}")
    parts.append(f"ENCOUNTER: {encounter.get('encounter_type')} / {encounter.get('department')}")
    parts.append("\nCHIEF COMPLAINTS (structured):")
    for c in encounter.get("complaints", []):
        parts.append(build_complaint_summary(c))
    hist = render_form(FORM_SCHEMAS["history"], encounter.get("history") or {})
    if hist:
        parts.append("\nPAST & PERSONAL HISTORY (documented only):")
        parts.append(hist)
    vitals = encounter.get("vitals") or {}
    if any(vitals.values()):
        parts.append("\nVITALS (documented):")
        for k, v in vitals.items():
            if v:
                parts.append(f"  - {k}: {v}")
    exam = render_form(FORM_SCHEMAS["examination"], encounter.get("examination") or {})
    if exam:
        parts.append("\nEXAMINATION (documented only):")
        parts.append(exam)
    spec = encounter.get("specialty") or {}
    if spec:
        peds = render_form(FORM_SCHEMAS["pediatrics"], spec)
        obs = render_form(FORM_SCHEMAS["obstetrics"], spec)
        specialty_text = peds if len(peds) >= len(obs) else obs
        if specialty_text:
            parts.append("\nSPECIALTY HISTORY (documented only):")
            parts.append(specialty_text)
    cardio = encounter.get("cardio") or {}
    if cardio.get("presentation"):
        pid = cardio["presentation"]
        cschema = cardio_data.get_presentation_schema(pid)
        crendered = render_form(cschema, cardio.get("answers") or {}) if cschema else ""
        parts.append(f"\nCARDIOVASCULAR PRESENTATION: {cschema['display_name'] if cschema else pid}")
        if crendered:
            parts.append(crendered)
        flags = cardio_data.compute_red_flags(pid, cardio.get("answers") or {})
        if flags:
            parts.append("DOCUMENTED RED FLAGS: " + "; ".join(flags))
    return "\n".join(parts)


HOPI_SYSTEM = (
    "You are a clinical documentation assistant for physicians. You convert structured, "
    "doctor-entered clinical data into professional medical prose. STRICT RULES: "
    "(1) Use ONLY the data provided. Never invent symptoms, negatives, examination findings, "
    "investigations, diagnoses, or medications. (2) A blank/absent field means 'not documented' "
    "- never write 'no history of...' unless it was explicitly provided. (3) Do not diagnose or "
    "prescribe. (4) Write in clear, chronological, third-person clinical English. Output plain text only."
)


def deterministic_chief_complaints(encounter) -> str:
    lines = []
    for i, c in enumerate(encounter.get("complaints", []), 1):
        answers = c.get("answers") or {}
        dur = _fmt_answer("duration", answers.get("duration"))
        name = c.get("display_name", "")
        lines.append(f"{i}. {name} for {dur}." if dur else f"{i}. {name}.")
    return "\n".join(lines) if lines else "No chief complaints documented."


class GenerateBody(BaseModel):
    encounter_id: str
    doc_type: str


DOC_TITLES = {
    "chief_complaints": "Chief Complaints",
    "hopi": "History of Presenting Illness",
    "full_history": "Full Clinical History",
    "examination": "Clinical Examination",
    "progress_note": "Progress Note",
    "discharge_summary": "Discharge Summary",
    "prescription": "Prescription",
    "cardiovascular_history": "Cardiovascular History",
}


CARDIO_SYSTEM = (
    "You are a clinical documentation assistant. Convert structured cardiovascular history "
    "(and, if present, a CLINICIAN-APPROVED ECG interpretation) into a professional CARDIOVASCULAR "
    "HISTORY note. STRICT RULES: use ONLY documented data; never invent symptoms, negatives, "
    "examination findings or ECG results; a blank field means 'not documented' (never write "
    "'no history of...' unless explicitly documented as absent); do not diagnose or prescribe. "
    "Use UPPERCASE major section headings (CHIEF COMPLAINT, HISTORY OF PRESENTING ILLNESS, "
    "FUNCTIONAL CAPACITY, CARDIOVASCULAR RISK FACTORS, PAST CARDIAC HISTORY, CURRENT MEDICATIONS, "
    "FAMILY HISTORY, ECG FINDINGS, RELEVANT DOCUMENTED NEGATIVES, CLINICAL SUMMARY) with "
    "sentence-case narrative beneath. Only include a section if data exists for it. Output plain text."
)


EXAM_SYSTEM = (
    "You are a clinical documentation assistant. Convert structured examination findings into a "
    "professional EXAMINATION note. Use ONLY documented findings; never invent normal findings for "
    "systems that were not documented. Output plain text with clear headings."
)


@api.post("/documents/generate")
async def generate_document(body: GenerateBody, user: dict = Depends(get_current_user)):
    e = await db.encounters.find_one({"id": body.encounter_id, "owner_id": user["user_id"]}, {"_id": 0})
    if not e:
        raise HTTPException(status_code=404, detail="Encounter not found")
    p = await db.patients.find_one({"id": e["patient_id"]}, {"_id": 0})

    ai_types = {"hopi", "full_history", "examination", "progress_note", "discharge_summary", "cardiovascular_history"}
    if body.doc_type in ai_types:
        # Unlimited document generation for all plans. We still record usage for admin
        # monitoring, and apply only a short-window burst guard to protect system resources.
        if not _burst_ok(user["user_id"]):
            raise HTTPException(
                status_code=429, detail="Too many documents in a short time. Please wait a moment and retry."
            )
        await check_and_increment_usage(user, "ai_generation", enforce=False)

    structured = build_structured_text(e, p)
    ai_generated = False
    model = None
    med_docs = []
    if body.doc_type == "chief_complaints":
        content = deterministic_chief_complaints(e)
    elif body.doc_type == "hopi":
        prompt = (
            "Generate the HISTORY OF PRESENTING ILLNESS as flowing clinical prose from the "
            f"following structured data. Begin with the earliest complaint chronologically.\n\n{structured}"
        )
        content = await ai_generate(HOPI_SYSTEM, prompt)
        ai_generated, model = True, "claude-sonnet-4-6"
    elif body.doc_type == "full_history":
        prompt = (
            "Generate a FULL CLINICAL HISTORY note (Chief Complaints, HOPI, and any documented "
            "past/personal history) from the structured data below. Only include sections for which "
            f"data was provided.\n\n{structured}"
        )
        content = await ai_generate(HOPI_SYSTEM, prompt)
        ai_generated, model = True, "claude-sonnet-4-6"
    elif body.doc_type == "examination":
        exam = render_form(FORM_SCHEMAS["examination"], e.get("examination") or {})
        vitals = e.get("vitals") or {}
        vitals_txt = "\n".join(f"  - {k}: {v}" for k, v in vitals.items() if v)
        if not exam and not vitals_txt:
            raise HTTPException(status_code=400, detail="No examination findings documented yet.")
        prompt = f"Generate a professional EXAMINATION note.\n\nVITALS:\n{vitals_txt}\n\nEXAMINATION FINDINGS:\n{exam}"
        content = await ai_generate(EXAM_SYSTEM, prompt)
        ai_generated, model = True, "claude-sonnet-4-6"
    elif body.doc_type == "progress_note":
        prompt = f"Generate a concise daily PROGRESS NOTE in SOAP style from the documented data only.\n\n{structured}"
        content = await ai_generate(HOPI_SYSTEM, prompt)
        ai_generated, model = True, "claude-sonnet-4-6"
    elif body.doc_type == "discharge_summary":
        prompt = (
            "Generate a DISCHARGE SUMMARY draft from the documented data only. Do not invent "
            f"treatment given, investigations, or diagnoses.\n\n{structured}"
        )
        content = await ai_generate(HOPI_SYSTEM, prompt)
        ai_generated, model = True, "claude-sonnet-4-6"
    elif body.doc_type == "cardiovascular_history":
        cardio = e.get("cardio") or {}
        if not cardio.get("presentation"):
            raise HTTPException(
                status_code=400, detail="Select a cardiovascular presentation and document the history first."
            )
        ecg = await db.ecg_studies.find_one(
            {
                "encounter_id": body.encounter_id,
                "owner_id": user["user_id"],
                "deleted_at": None,
                "review_status": {"$in": ["CLINICIAN_CONFIRMED", "CLINICIAN_EDITED"]},
            },
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        ecg_txt = ""
        if ecg:
            ai = ecg.get("ai_interpretation") or {}
            ecg_txt = "\n\nCLINICIAN-APPROVED ECG INTERPRETATION:\n" + (
                ecg.get("clinician_interpretation") or ai.get("rapid_read") or ""
            )
        prompt = (
            f"Generate a CARDIOVASCULAR HISTORY note from the structured data below."
            f"{ecg_txt}\n\nSTRUCTURED DATA:\n{structured}"
        )
        content = await ai_generate(CARDIO_SYSTEM, prompt)
        ai_generated, model = True, "claude-sonnet-4-6"
    elif body.doc_type == "prescription":
        med_docs = (
            await db.patient_medications.find(
                {"patient_id": e["patient_id"], "owner_id": user["user_id"], "deleted_at": None}, {"_id": 0}
            )
            .sort("created_at", -1)
            .to_list(100)
        )
        if not med_docs:
            raise HTTPException(status_code=400, detail="No medications yet. Add or extract medications first.")
        lines = ["Rx"]
        for i, m in enumerate(med_docs, 1):
            name = m.get("brand_name") or m.get("generic_name") or "Medication"
            parts = [f"{i}. {name}"]
            if m.get("strength"):
                parts.append(m["strength"])
            detail = " · ".join([x for x in [m.get("route"), m.get("frequency"), m.get("duration")] if x])
            line = " ".join(parts)
            if detail:
                line += f"\n    {detail}"
            if m.get("indication"):
                line += f"  (for {m['indication']})"
            lines.append(line)
        content = "\n".join(lines)
    else:
        raise HTTPException(status_code=400, detail="Unknown document type")

    did = str(uuid.uuid4())
    doc = {
        "id": did,
        "owner_id": user["user_id"],
        "patient_id": e["patient_id"],
        "encounter_id": body.encounter_id,
        "type": body.doc_type,
        "title": DOC_TITLES.get(body.doc_type, "Document"),
        "content": content,
        "medications": med_docs,
        "ai_generated": ai_generated,
        "provenance": {
            "generated_by": "AI_GENERATION" if ai_generated else "SYSTEM",
            "model": model,
            "source_data_version": e.get("updated_at"),
        },
        "patient_name": (f"{p.get('first_name', '')} {p.get('last_name', '') or ''}".strip() if p else ""),
        "version": 1,
        "deleted_at": None,
        "created_at": iso(),
        "updated_at": iso(),
    }
    await db.documents.insert_one(dict(doc))
    await log_audit(user, "document_generated", e["patient_id"])
    doc.pop("_id", None)
    return doc


@api.get("/documents")
async def list_documents(
    user: dict = Depends(get_current_user), patient_id: Optional[str] = None, doc_type: Optional[str] = None
):
    q: Dict[str, Any] = {"owner_id": user["user_id"], "deleted_at": None}
    if patient_id:
        q["patient_id"] = patient_id
    if doc_type and doc_type != "All":
        q["type"] = doc_type
    docs = await db.documents.find(q, {"_id": 0, "content": 0}).sort("created_at", -1).to_list(1000)
    return docs


@api.get("/documents/{did}")
async def get_document(did: str, user: dict = Depends(get_current_user)):
    d = await db.documents.find_one({"id": did, "owner_id": user["user_id"]}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Document not found")
    return d


class DocEditBody(BaseModel):
    content: str
    title: Optional[str] = None


@api.patch("/documents/{did}")
async def edit_document(did: str, body: DocEditBody, user: dict = Depends(get_current_user)):
    d = await db.documents.find_one({"id": did, "owner_id": user["user_id"]}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Document not found")
    updates = {"content": body.content, "updated_at": iso(), "version": d.get("version", 1) + 1}
    if body.title:
        updates["title"] = body.title
    await db.documents.update_one({"id": did}, {"$set": updates})
    await log_audit(user, "document_edited", d["patient_id"])
    return await db.documents.find_one({"id": did}, {"_id": 0})


async def _pdf_response(did: str, user: dict) -> Response:
    d = await db.documents.find_one({"id": did, "owner_id": user["user_id"]}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Document not found")
    p = await db.patients.find_one({"id": d["patient_id"]}, {"_id": 0})
    pdf_bytes = await run_in_threadpool(build_pdf, d, p, user)
    await log_audit(user, "document_exported", d["patient_id"])
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{d["title"]}.pdf"', "Referrer-Policy": "no-referrer"},
    )


@api.get("/documents/{did}/pdf")
async def document_pdf(did: str, user: dict = Depends(get_current_user)):
    return await _pdf_response(did, user)


@api.post("/documents/{did}/pdf-link")
async def document_pdf_link(did: str, user: dict = Depends(get_current_user)):
    """Short-lived link to the PDF, so the client never puts the session token in a URL."""
    if not await db.documents.find_one({"id": did, "owner_id": user["user_id"]}, {"_id": 1}):
        raise HTTPException(status_code=404, detail="Document not found")
    return _signed_link("document_pdf", f"documents/{did}/pdf", did, user["user_id"])


@api.get("/signed/documents/{did}/pdf")
async def signed_document_pdf(
    did: str,
    uid: Optional[str] = Query(None, max_length=64),
    exp: Optional[int] = Query(None),
    sig: Optional[str] = Query(None, max_length=64),
):
    user = await _user_from_signed_link("document_pdf", did, uid, exp, sig)
    return await _pdf_response(did, user)


def build_pdf(doc, patient, user) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable

    buf = io.BytesIO()
    pdf = SimpleDocTemplate(
        buf, pagesize=A4, topMargin=20 * mm, bottomMargin=18 * mm, leftMargin=18 * mm, rightMargin=18 * mm
    )
    styles = getSampleStyleSheet()
    navy = colors.HexColor("#0A192F")
    muted = colors.HexColor("#64748B")
    h_style = ParagraphStyle("hd", parent=styles["Title"], textColor=navy, fontSize=20, spaceAfter=2)
    clinic_style = ParagraphStyle("clinic", parent=styles["Normal"], textColor=muted, fontSize=10)
    meta_style = ParagraphStyle("meta", parent=styles["Normal"], fontSize=10, leading=15)
    title_style = ParagraphStyle("title", parent=styles["Heading2"], textColor=navy, fontSize=14, spaceBefore=8)
    body_style = ParagraphStyle("body", parent=styles["Normal"], fontSize=11, leading=17)
    footer_style = ParagraphStyle("footer", parent=styles["Normal"], fontSize=8, textColor=muted)

    prof = user.get("profile", {}) or {}
    clinic = prof.get("clinic") or "MediOS Clinic"
    story = [
        Paragraph("MediOS", h_style),
        Paragraph(clinic, clinic_style),
        Spacer(1, 6),
        HRFlowable(width="100%", thickness=1, color=navy),
        Spacer(1, 10),
    ]

    pname = f"{patient.get('first_name', '')} {patient.get('last_name', '') or ''}".strip() if patient else ""
    meta = (
        f"<b>Doctor:</b> {user.get('name', '')} &nbsp;&nbsp; "
        f"<b>Reg No:</b> {prof.get('registration_number') or '-'}<br/>"
        f"<b>Patient:</b> {pname} &nbsp;&nbsp; "
        f"<b>MRN:</b> {(patient or {}).get('mrn', '-')}<br/>"
        f"<b>Date:</b> {doc.get('created_at', '')[:10]}"
    )
    story += [
        Paragraph(meta, meta_style),
        Spacer(1, 8),
        Paragraph(doc.get("title", "Document"), title_style),
        Spacer(1, 4),
    ]

    if doc.get("type") == "prescription" and doc.get("medications"):
        from reportlab.platypus import Table, TableStyle

        rx_style = ParagraphStyle("rx", parent=styles["Title"], textColor=navy, fontSize=22, spaceAfter=6)
        story.append(Paragraph("&#8478;", rx_style))  # Rx symbol
        rows = [["#", "Medication", "Strength", "Route / Frequency / Duration"]]
        for i, m in enumerate(doc["medications"], 1):
            name = m.get("brand_name") or m.get("generic_name") or "Medication"
            detail = " / ".join([x for x in [m.get("route"), m.get("frequency"), m.get("duration")] if x]) or "-"
            rows.append([str(i), name, m.get("strength") or "-", detail])
        table = Table(rows, colWidths=[24, 150, 80, 170])
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), navy),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 10),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(table)
    else:
        for para in (doc.get("content") or "").split("\n"):
            if para.strip():
                story.append(Paragraph(para.replace("<", "&lt;").replace(">", "&gt;"), body_style))
            else:
                story.append(Spacer(1, 6))

    story += [
        Spacer(1, 16),
        HRFlowable(width="100%", thickness=0.5, color=muted),
        Spacer(1, 4),
        Paragraph("Generated using MediOS", footer_style),
    ]
    pdf.build(story)
    return buf.getvalue()


# ============================ MEDICATIONS / OCR =============================

OCR_SYSTEM = (
    "You are a medical OCR assistant. Extract medications from the prescription image. "
    'Return ONLY a JSON array. Each item: {"generic_name": str, "brand_name": str|null, '
    '"strength": str|null, "route": str|null, "frequency": str|null, "duration": str|null, '
    '"indication": str|null}. Extract only what is clearly legible. Never invent drugs. '
    "If nothing legible, return []. Output raw JSON only, no markdown fences."
)


class ExtractBody(BaseModel):
    attachment_id: str


@api.post("/medications/extract")
async def extract_medications(body: ExtractBody, user: dict = Depends(get_current_user)):
    att = await db.attachments.find_one({"id": body.attachment_id, "owner_id": user["user_id"]}, {"_id": 0})
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found")
    if not att.get("content_type", "").startswith("image/"):
        raise HTTPException(status_code=400, detail="OCR supports image attachments only")
    content, _ = await run_in_threadpool(get_object, att["storage_path"])
    b64 = base64.b64encode(content).decode()
    await check_and_increment_usage(user, "ocr", enforce=False)
    raw = await ai_generate(OCR_SYSTEM, "Extract all medications from this prescription image.", image_b64=b64)
    import json

    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[1] if "\n" in text else text
    try:
        meds = json.loads(text)
        if not isinstance(meds, list):
            meds = []
    except Exception:
        logger.warning("OCR parse failed: %s", raw[:200])
        meds = []
    for m in meds:
        m["source"] = "AI_OCR"
        m["id"] = str(uuid.uuid4())
    return {"medications": meds, "raw": raw}


class ConfirmMedsBody(BaseModel):
    patient_id: str
    encounter_id: Optional[str] = None
    medications: List[Dict[str, Any]]


@api.post("/medications/confirm")
async def confirm_medications(body: ConfirmMedsBody, user: dict = Depends(get_current_user)):
    saved = []
    for m in body.medications:
        rec = {
            "id": str(uuid.uuid4()),
            "owner_id": user["user_id"],
            "patient_id": body.patient_id,
            "encounter_id": body.encounter_id,
            "generic_name": m.get("generic_name"),
            "brand_name": m.get("brand_name"),
            "strength": m.get("strength"),
            "route": m.get("route"),
            "frequency": m.get("frequency"),
            "duration": m.get("duration"),
            "indication": m.get("indication"),
            "source": m.get("source", "DOCTOR"),
            "deleted_at": None,
            "created_at": iso(),
        }
        await db.patient_medications.insert_one(dict(rec))
        rec.pop("_id", None)
        saved.append(rec)
    await log_audit(user, "medication_added", body.patient_id)
    return {"saved": saved}


# ============================ ATTACHMENTS ===================================


@api.post("/upload")
async def upload_file(
    file: UploadFile = File(...),
    patient_id: Optional[str] = Query(None),
    encounter_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 15MB)")
    ext = (file.filename or "file").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else "bin"
    aid = str(uuid.uuid4())
    path = f"{APP_NAME}/uploads/{user['user_id']}/{aid}.{ext}"
    ct = file.content_type or "application/octet-stream"
    try:
        result = await run_in_threadpool(put_object, path, data, ct)
    except requests.HTTPError as ex:
        code = ex.response.status_code if ex.response is not None else 500
        if code == 402:
            raise HTTPException(status_code=402, detail="Storage limit reached.")
        raise HTTPException(status_code=502, detail="Upload failed")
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
        if not await db.encounters.find_one({"id": att["encounter_id"], "owner_id": user_id}, {"_id": 1}):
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


@api.get("/files/{aid}")
async def get_file(aid: str, user: dict = Depends(get_current_user)):
    """Owner-only download (Bearer header)."""
    return await _file_response(aid, user)


@api.post("/files/{aid}/link")
async def get_file_link(aid: str, user: dict = Depends(get_current_user)):
    """Short-lived link to the file, so the client never puts the session token in a URL."""
    if not await _owned_attachment(aid, user["user_id"]):
        raise HTTPException(status_code=404, detail="File not found")
    return _signed_link("file", f"files/{aid}", aid, user["user_id"])


@api.get("/signed/files/{aid}")
async def signed_file(
    aid: str,
    uid: Optional[str] = Query(None, max_length=64),
    exp: Optional[int] = Query(None),
    sig: Optional[str] = Query(None, max_length=64),
):
    user = await _user_from_signed_link("file", aid, uid, exp, sig)
    return await _file_response(aid, user)


def _signed_link(kind: str, resource_path: str, resource_id: str, user_id: str) -> dict:
    query, exp = signed_urls.build_query(SIGNED_URL_SECRET, kind, resource_id, user_id, SIGNED_URL_TTL)
    return {
        "url": f"/api/signed/{resource_path}?{query}",
        "expires_at": datetime.fromtimestamp(exp, timezone.utc).isoformat(),
        "expires_in": SIGNED_URL_TTL,
    }


async def _user_from_signed_link(
    kind: str, resource_id: str, uid: Optional[str], exp: Optional[int], sig: Optional[str]
) -> dict:
    """Verify the signature, then load the signing user. Every failure is the same 401 (no oracle)."""
    if not uid or exp is None or not sig or not signed_urls.verify(SIGNED_URL_SECRET, kind, resource_id, uid, exp, sig):
        raise HTTPException(status_code=401, detail=SIGNED_LINK_INVALID)
    user = await db.users.find_one({"user_id": uid}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=401, detail=SIGNED_LINK_INVALID)
    return user


# ============================ DASHBOARD =====================================


@api.get("/dashboard")
async def dashboard(user: dict = Depends(get_current_user)):
    today = now_utc().date().isoformat()
    all_enc = await db.encounters.find({"owner_id": user["user_id"], "deleted_at": None}, {"_id": 0}).to_list(2000)
    today_enc = [e for e in all_enc if (e.get("encounter_date") or "")[:10] == today]
    patient_ids_today = list({e["patient_id"] for e in today_enc})
    today_patients = await db.patients.find({"id": {"$in": patient_ids_today}}, {"_id": 0}).to_list(200)
    docs = (
        await db.documents.find({"owner_id": user["user_id"], "deleted_at": None}, {"_id": 0, "content": 0})
        .sort("created_at", -1)
        .to_list(500)
    )
    today_docs = [d for d in docs if (d.get("created_at") or "")[:10] == today]
    pending = [e for e in all_enc if e.get("status") == "draft"]
    recent_patients = (
        await db.patients.find({"owner_id": user["user_id"], "deleted_at": None}, {"_id": 0})
        .sort("created_at", -1)
        .to_list(5)
    )
    total_patients = await db.patients.count_documents({"owner_id": user["user_id"], "deleted_at": None})
    return {
        "today_patients": today_patients,
        "pending_documentation": pending[:10],
        "recent_patients": recent_patients,
        "recent_documents": docs[:5],
        "stats": {
            "patients_today": len(patient_ids_today),
            "documents_completed": len(today_docs),
            "documents_pending": len(pending),
            "total_patients": total_patients,
        },
    }


# ============================ USAGE / SUBSCRIPTION ==========================

# Document generation is UNLIMITED for every plan (dev/testing configuration).
# Usage is still recorded for admin monitoring. These "limits" are effectively
# unlimited and are retained only so existing reads keep working.
PLAN_LIMITS = {"FREE": 10**9, "PRO": 10**9, "CLINIC": 10**9, "HOSPITAL": 10**9}

# Lightweight in-memory burst guard against runaway abuse (not a subscription cap).
_BURST_WINDOW_SEC = 60
_BURST_MAX = 30
_burst_hits: Dict[str, list] = {}


def _burst_ok(user_id: str) -> bool:
    import time

    now = time.time()
    hits = [t for t in _burst_hits.get(user_id, []) if now - t < _BURST_WINDOW_SEC]
    if len(hits) >= _BURST_MAX:
        _burst_hits[user_id] = hits
        return False
    hits.append(now)
    _burst_hits[user_id] = hits
    return True


async def check_and_increment_usage(user, feature, enforce=True) -> bool:
    period = now_utc().strftime("%Y-%m")
    await db.usage_records.update_one(
        {"user_id": user["user_id"], "feature": feature, "period": period},
        {"$inc": {"usage_count": 1}, "$set": {"organization_id": user["user_id"]}},
        upsert=True,
    )
    return True


@api.get("/usage")
async def get_usage(user: dict = Depends(get_current_user)):
    period = now_utc().strftime("%Y-%m")
    recs = await db.usage_records.find({"user_id": user["user_id"], "period": period}, {"_id": 0}).to_list(50)
    usage = {r["feature"]: r["usage_count"] for r in recs}
    return {"period": period, "usage": usage, "ai_limit": None, "unlimited": True}


@api.get("/admin/usage")
async def admin_usage(user: dict = Depends(get_current_user)):
    """Aggregate document-generation activity across users for admin monitoring."""
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Admin access required")
    period = now_utc().strftime("%Y-%m")
    recs = await db.usage_records.find({"feature": "ai_generation", "period": period}, {"_id": 0}).to_list(5000)
    total = sum(r.get("usage_count", 0) for r in recs)
    by_user = sorted(
        [{"user_id": r["user_id"], "count": r.get("usage_count", 0)} for r in recs],
        key=lambda x: x["count"],
        reverse=True,
    )
    return {"period": period, "total_documents": total, "active_users": len(recs), "by_user": by_user}


@api.get("/admin/overview")
async def admin_overview(user: dict = Depends(get_current_user)):
    """High-level platform stats for the admin dashboard."""
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Admin access required")
    period = now_utc().strftime("%Y-%m")
    docs_month = await db.usage_records.find({"feature": "ai_generation", "period": period}, {"_id": 0}).to_list(5000)
    ecg_month = await db.usage_records.find({"feature": "ecg_analysis", "period": period}, {"_id": 0}).to_list(5000)
    return {
        "period": period,
        "totals": {
            "users": await db.users.count_documents({}),
            "patients": await db.patients.count_documents({}),
            "encounters": await db.encounters.count_documents({}),
            "documents": await db.documents.count_documents({}),
            "ecgs": await db.ecg_studies.count_documents({"deleted_at": None}),
        },
        "this_month": {
            "documents_generated": sum(r.get("usage_count", 0) for r in docs_month),
            "ecgs_analyzed": sum(r.get("usage_count", 0) for r in ecg_month),
            "active_doctors": len({r["user_id"] for r in docs_month}),
        },
    }


@api.get("/admin/users")
async def admin_users(user: dict = Depends(get_current_user)):
    """Per-user breakdown for the admin dashboard."""
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Admin access required")
    period = now_utc().strftime("%Y-%m")
    users = await db.users.find({}, {"_id": 0}).sort("created_at", -1).to_list(2000)
    usage = await db.usage_records.find({"period": period}, {"_id": 0}).to_list(10000)
    by_user: Dict[str, Dict[str, int]] = {}
    for r in usage:
        by_user.setdefault(r["user_id"], {})[r["feature"]] = r.get("usage_count", 0)
    out = []
    for u in users:
        uid = u["user_id"]
        um = by_user.get(uid, {})
        out.append(
            {
                "user_id": uid,
                "name": u.get("name"),
                "email": u.get("email"),
                "role": u.get("role"),
                "plan": u.get("plan"),
                "specialization": (u.get("profile") or {}).get("specialization"),
                "onboarded": u.get("onboarded", False),
                "created_at": u.get("created_at"),
                "patients": await db.patients.count_documents({"owner_id": uid}),
                "encounters": await db.encounters.count_documents({"owner_id": uid}),
                "ecgs": await db.ecg_studies.count_documents({"owner_id": uid, "deleted_at": None}),
                "documents_this_month": um.get("ai_generation", 0),
                "ecgs_this_month": um.get("ecg_analysis", 0),
            }
        )
    return {"period": period, "users": out}


@api.get("/clinical/architecture")
async def clinical_architecture(user: dict = Depends(get_current_user)):
    """Read-only: exposes the clinical module registry + migration status (evidence for Part 2)."""
    orch = clinical.engines.ClinicalIntelligenceOrchestrator(db)
    mig = await clinical.migrations.status(db)
    return {
        "architecture": "modular-monolith (FastAPI + MongoDB)",
        "stage": "Part 2 — foundation only (no clinical reasoning executed)",
        "modules": orch.registry(),
        "reused_collections": clinical.schema.REUSED,
        "clinical_collections": clinical.schema.ALL_COLLECTIONS,
        "migration": mig,
    }


@api.get("/admin/clinical/migration")
async def admin_clinical_migration(user: dict = Depends(get_current_user)):
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Admin access required")
    return await clinical.migrations.status(db)


@api.get("/subscription")
async def get_subscription(user: dict = Depends(get_current_user)):
    plans = [
        {
            "id": "FREE",
            "name": "Free",
            "price": "\u20b90",
            "features": ["Unlimited AI documents", "ECG & cardiology tools", "PDF export"],
        },
        {
            "id": "PRO",
            "name": "Pro",
            "price": "\u20b9499/mo",
            "features": ["Unlimited documentation", "PDF export", "OCR"],
        },
        {
            "id": "CLINIC",
            "name": "Clinic",
            "price": "\u20b91,999/mo",
            "features": ["Multiple doctors", "Shared templates"],
        },
        {"id": "HOSPITAL", "name": "Hospital", "price": "Custom", "features": ["Advanced admin", "Analytics", "SSO"]},
    ]
    return {"current_plan": user.get("plan", "FREE"), "plans": plans}


# ============================ AUDIT =========================================


async def log_audit(user, action, patient_id=None):
    try:
        await db.audit_logs.insert_one(
            {
                "id": str(uuid.uuid4()),
                "user_id": user["user_id"],
                "organization_id": user["user_id"],
                "patient_id": patient_id,
                "action": action,
                "timestamp": iso(),
            }
        )
    except Exception:
        pass


# ============================ STARTUP =======================================


async def startup():
    try:
        await db.users.create_index("email", unique=True)
        await db.users.create_index("user_id", unique=True)
        await db.user_sessions.create_index("session_token", unique=True)
        await db.user_sessions.create_index("expires_at", expireAfterSeconds=0)
        await db.patients.create_index([("owner_id", 1), ("created_at", -1)])
        await db.encounters.create_index([("owner_id", 1), ("patient_id", 1)])
        await db.documents.create_index([("owner_id", 1), ("created_at", -1)])
        await db.complaints.create_index("name")
    except Exception as ex:
        logger.warning("index setup: %s", ex)
    # Clinical foundation (Part 2): additive, idempotent, non-destructive.
    try:
        res = await clinical.migrations.apply(db)
        logger.info(
            "clinical migration %s: +%d collections, %d indexes, seeded=%s",
            res["migration_id"],
            len(res["collections_created"]),
            res["indexes_ensured"],
            res.get("seeded"),
        )
    except Exception as ex:
        logger.warning("clinical migration: %s", ex)
    try:  # Part 4: versioned knowledge indexes + GM knowledge seed (awaiting human review)
        await db["guideline_jobs"].update_many(
            {"status": "running"}, {"$set": {"status": "failed", "error": "Server restarted — run again"}}
        )
        await db[_S_KD].update_many(
            {"processing_status": "processing"},
            {
                "$set": {
                    "processing_status": "failed",
                    "status": "draft",
                    "extraction_error": "Server restarted during extraction — re-run extraction",
                }
            },
        )
        from clinical import knowledge_seed

        logger.info("knowledge seed: %s", await knowledge_seed.apply(db))
    except Exception as ex:
        logger.warning("knowledge seed: %s", ex)
    try:
        existing = await db.complaints.count_documents({"is_custom": False})
        docs = get_complaint_docs()
        if existing < len(docs):
            for d in docs:
                await db.complaints.update_one({"id": d["id"]}, {"$set": d}, upsert=True)
            logger.info("Seeded %d complaints", len(docs))
    except Exception as ex:
        logger.warning("seed complaints: %s", ex)
    try:
        await run_in_threadpool(init_storage)
    except Exception as ex:
        logger.warning("storage init: %s", ex)
    try:
        if runtime_config.demo_seed_enabled():
            await seed_demo()
        elif runtime_config.is_production():
            # Remove a demo session a non-production boot may have left in this database.
            removed = await db.user_sessions.delete_many({"session_token": DEMO_TOKEN})
            if removed.deleted_count:
                logger.warning("APP_ENV=production: removed the seeded demo session token")
        else:
            logger.info("demo seeding disabled (SEED_DEMO)")
    except Exception as ex:
        logger.warning("seed demo: %s", ex)


DEMO_EMAIL = "demo@medios.app"
DEMO_TOKEN = "medios-demo-session-token-2026"


async def seed_demo():
    """Idempotent demo doctor, session token and sample patients for QA/demo."""
    user = await db.users.find_one({"email": DEMO_EMAIL}, {"_id": 0})
    if not user:
        uid = "user_demodoctor01"
        await db.users.insert_one(
            {
                "user_id": uid,
                "email": DEMO_EMAIL,
                "name": "Dr. Demo Doctor",
                "picture": None,
                "onboarded": True,
                "role": "Doctor",
                "plan": "PRO",
                "profile": {
                    "specialization": "General Medicine",
                    "registration_number": "MCI-DEMO-2026",
                    "clinic": "MediOS Demo Hospital",
                    "documentation_style": "Formal",
                },
                "created_at": iso(),
            }
        )
        user = await db.users.find_one({"user_id": uid}, {"_id": 0})
    uid = user["user_id"]
    await db.user_sessions.update_one(
        {"session_token": DEMO_TOKEN},
        {
            "$set": {
                "session_token": DEMO_TOKEN,
                "user_id": uid,
                "created_at": iso(),
                "expires_at": now_utc() + timedelta(days=3650),
            }
        },
        upsert=True,
    )
    if await db.patients.count_documents({"owner_id": uid}) == 0:
        samples = [
            {
                "first_name": "Rahul",
                "last_name": "Kumar",
                "age": 35,
                "sex": "Male",
                "blood_group": "B+",
                "phone": "+91 98765 43210",
                "allergies": [],
            },
            {
                "first_name": "Priya",
                "last_name": "Sharma",
                "age": 28,
                "sex": "Female",
                "blood_group": "O+",
                "phone": "+91 91234 56780",
                "allergies": ["Penicillin"],
            },
            {
                "first_name": "Aarav",
                "last_name": "Mehta",
                "age": 4,
                "sex": "Male",
                "blood_group": "A+",
                "phone": "+91 90000 11122",
                "allergies": [],
            },
        ]
        for i, s in enumerate(samples):
            s.update(
                {
                    "id": str(uuid.uuid4()),
                    "owner_id": uid,
                    "patient_number": f"P{i + 1:05d}",
                    "mrn": f"MRN{i + 1:06d}",
                    "deleted_at": None,
                    "created_at": iso(),
                    "updated_at": iso(),
                }
            )
            await db.patients.insert_one(dict(s))
        logger.info("Seeded demo patients")


async def shutdown():
    client.close()


from clinical.encounter_api import build_router as _build_clinical_router  # noqa: E402

api.include_router(_build_clinical_router(db, get_current_user, is_admin, ai_generate))
from clinical.knowledge_api import build_knowledge_router as _build_knowledge_router  # noqa: E402
from clinical.knowledge_ingest import make_ocr as _make_ocr  # noqa: E402

_knowledge_router = _build_knowledge_router(
    db, get_current_user, is_admin, put_object, get_object, _make_ocr(EMERGENT_LLM_KEY) if EMERGENT_LLM_KEY else None
)
api.include_router(_knowledge_router)
from clinical.guideline_api import build_guideline_router as _build_guideline_router  # noqa: E402

_S_KD = "knowledge_documents"

api.include_router(
    _build_guideline_router(
        db, get_current_user, is_admin, ai_generate, put_object, _knowledge_router.schedule_processing
    )
)
app.include_router(api)

# Request-size limit for JSON clinical APIs (file upload has its own 15 MB limit).
_MAX_CLINICAL_BODY = 256 * 1024


@app.middleware("http")
async def limit_clinical_body(request, call_next):
    if (
        request.url.path.startswith("/api/clinical")
        and request.method in ("POST", "PUT", "PATCH")
        and request.url.path not in ("/api/clinical/knowledge/documents", "/api/clinical/guidelines/hospital/documents")
    ):  # uploads have their own 20 MB limit
        try:
            size = int(request.headers.get("content-length") or 0)
        except ValueError:
            size = 0
        if size > _MAX_CLINICAL_BODY:
            from fastapi.responses import JSONResponse

            return JSONResponse({"detail": "Request body too large"}, status_code=413)
    return await call_next(request)


# CORS: browsers may call the API only from the MediOS preview/published web app. Native
# apps send no Origin header and are unaffected. Override with CORS_ORIGINS (comma list)
# and/or CORS_ORIGIN_REGEX.
_cors_origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
_cors_regex = os.environ.get(
    "CORS_ORIGIN_REGEX",
    r"https://([a-z0-9-]+\.)*(emergentagent\.com|emergent\.host|emergentcf\.cloud)"
    r"|http://localhost(:\d+)?|http://127\.0\.0\.1(:\d+)?",
)
app.add_middleware(
    CORSMiddleware,
    allow_credentials=False,
    allow_origins=_cors_origins,
    allow_origin_regex=_cors_regex,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
