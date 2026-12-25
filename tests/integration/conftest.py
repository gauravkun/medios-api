"""Shared setup for the integration suite (a real Mongo and a running API; see WORKFLOWS.md).

Two things used to live only in the old preview database, so a fresh database failed with 401/403:
* the knowledge reviewers and the demo hospital that the guideline and knowledge tests sign in as;
* a real AI provider key. Tests that call the model carry `@pytest.mark.ai` and are skipped, with a
  visible reason, when `ANTHROPIC_API_KEY` is not set in the test environment.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

import pytest
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
load_dotenv(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env")
)  # like the legacy tests; real env vars win
from app.clinical import guideline_logic as GL  # noqa: E402

REVIEWER1_TOKEN = "medios-test-reviewer1-token"
REVIEWER2_TOKEN = "medios-test-reviewer2-token"
ORG_ID = "org_test_hospital_01"
ORG_NAME = "Demo Hospital (Gujarat STG)"  # the guideline tests assert this name
ICMR_KEY = "icmr_amr_2019"
DEMO_USER_ID = "user_demodoctor01"  # created by the demo seed (SEED_DEMO=1)
STE_PATIENT_ID = "9375f1fa-95d4-4432-9660-d0c5462a1389"  # ids the legacy tests hard-code
PULSE_PATIENT_ID = "72d0dc47-55d4-402f-9661-4f3e15e6fd40"


def pytest_collection_modifyitems(config, items):
    if os.environ.get("ANTHROPIC_API_KEY"):
        return
    skip_ai = pytest.mark.skip(reason="needs ANTHROPIC_API_KEY (real model call); set it to run these")
    for item in items:
        if "ai" in item.keywords:
            item.add_marker(skip_ai)


@pytest.fixture(scope="session", autouse=True)
def provisioned_test_identities():
    """Idempotently create reviewer 1 (admin of a demo hospital) and reviewer 2 (no hospital).

    Written straight to the database, the same way the demo seed does, because the real sign-in
    needs a Google token. Synthetic identities only; the tokens are meaningless outside a test DB.
    """
    url, name = os.environ.get("MONGO_URL"), os.environ.get("DB_NAME")
    if not url or not name:
        pytest.skip("MONGO_URL and DB_NAME are needed to provision test users")
    if not any(word in name.lower() for word in ("test", "ci")):
        # These users carry known tokens and reviewer rights: never create them in a real database.
        pytest.exit(
            f"Refusing to provision test identities in database '{name}': its name must contain 'test' or 'ci'."
        )
    db = MongoClient(url, serverSelectionTimeoutMS=5000)[name]
    now = datetime.now(timezone.utc)
    stamp = now.isoformat()
    people = [
        ("user_testreviewer01", "reviewer1@example.test", "Test Reviewer One", REVIEWER1_TOKEN, ORG_ID),
        ("user_testreviewer02", "reviewer2@example.test", "Test Reviewer Two", REVIEWER2_TOKEN, None),
    ]
    for uid, email, display, token, org in people:
        db.users.update_one(
            {"user_id": uid},
            {
                "$set": {
                    "email": email,
                    "name": display,
                    "role": "Doctor",
                    "plan": "PRO",
                    "onboarded": True,
                    "knowledge_reviewer": True,
                    "org_id": org,
                },
                "$setOnInsert": {"user_id": uid, "created_at": stamp},
            },
            upsert=True,
        )
        db.user_sessions.update_one(
            {"session_token": token},
            {"$set": {"user_id": uid, "created_at": stamp, "expires_at": now + timedelta(days=3650)}},
            upsert=True,
        )
    db.organizations.update_one(
        {"id": ORG_ID},
        {
            "$set": {"name": ORG_NAME, "admins": ["user_testreviewer01"], "created_by": "user_testreviewer01"},
            "$setOnInsert": {"id": ORG_ID, "invite_code": "TESTHO", "created_at": stamp},
        },
        upsert=True,
    )
    _provision_guideline_records(db, stamp)
    _provision_demo_patients(db, stamp)
    yield


def _provision_guideline_records(db, stamp: str) -> None:
    """Synthetic stand-ins for data the old preview database held (AI-extracted from real PDFs).

    The tests check permissions, scoping and the decide/apply flow, not clinical content, so every
    record here is labelled synthetic and carries a page and quote as the real extraction would.
    """
    base = {"created_at": stamp, "status": "awaiting_review", "processing_status": "indexed"}
    db.knowledge_documents.update_one(
        {"id": "doc_test_icmr"},
        {"$set": {**base, "title": "TEST synthetic national guideline", "source_key": ICMR_KEY, "org_id": None}},
        upsert=True,
    )
    db.knowledge_documents.update_one(
        {"id": "doc_test_hospital"},
        {
            "$set": {
                **base,
                "title": "Gujarat STG (synthetic test copy)",
                "source_key": "org_test_stg",
                "org_id": ORG_ID,
            }
        },
        upsert=True,
    )
    item = [{"text": "TEST synthetic statement", "page": 1, "quote": "TEST synthetic verbatim quote"}]
    for key in GL.SYNDROMES:
        db.guideline_logic.update_one(
            {"id": f"logic_test_chief_{key}"},
            {
                "$set": {
                    "scope": "chief",
                    "org_id": None,
                    "syndrome_key": key,
                    "version": 1,
                    # Malaria stays awaiting review, as in the old data: tests record that a hospital cannot
                    # build on national logic nobody has approved. The other syndromes are approved.
                    "status": "awaiting_review" if key == "malaria" else "approved",
                    "covered": True,
                    "fields": {f: (item if f == "first_line" else []) for f in GL.FIELDS},
                    "created_by": "user_testreviewer01",
                    "created_by_kind": "synthetic_test",
                    "created_at": stamp,
                }
            },
            upsert=True,
        )
    db.guideline_diffs.update_one(
        {"id": "diff_test_malaria"},
        {
            "$set": {
                "org_id": ORG_ID,
                "syndrome_key": "malaria",
                "title": "TEST synthetic difference",
                "document_id": "doc_test_hospital",
                "document_title": "Gujarat STG (synthetic test copy)",
                "chief_logic_id": "logic_test_chief_malaria",
                "chief_version": 1,
                "chief_status": "awaiting_review",
                "items": [
                    {
                        "id": "item_test_malaria_1",
                        "field": "first_line",
                        "type": "add",
                        "icmr_index": None,
                        "icmr_text": None,
                        "icmr_page": None,
                        "hospital_text": "TEST synthetic hospital statement",
                        "page": 1,
                        "quote": "TEST synthetic hospital quote",
                        "decision": "pending",
                    },
                    {  # already decided, so the idempotent re-decide test has something to repeat
                        "id": "item_test_malaria_2",
                        "field": "notes",
                        "type": "add",
                        "icmr_index": None,
                        "icmr_text": None,
                        "icmr_page": None,
                        "hospital_text": "TEST synthetic rejected statement",
                        "page": 1,
                        "quote": "TEST synthetic rejected quote",
                        "decision": "rejected",
                        "decided_by": "user_testreviewer01",
                    },
                ],
                "covered": True,
                "pages_used": [1],
                "dropped_unverified": 0,
                "status": "open",
                "created_at": stamp,
            }
        },
        upsert=True,
    )


def _provision_demo_patients(db, stamp: str) -> None:
    """Two synthetic patients owned by the demo doctor, under the ids the legacy tests hard-code."""
    if not db.users.find_one({"user_id": DEMO_USER_ID}):
        pytest.exit("The demo doctor is missing: start the API with SEED_DEMO=1 against this database first.")
    for pid, first, last in (
        # Names must never occur in test content: the PHI guard refuses writes containing a known patient name.
        (STE_PATIENT_ID, "Fixtureone", "Inferiorstemi"),
        (PULSE_PATIENT_ID, "Fixturetwo", "Pulsebp"),
    ):
        db.patients.update_one(
            {"id": pid},
            {
                "$set": {"owner_id": DEMO_USER_ID, "first_name": first, "last_name": last, "age": 58, "sex": "Male"},
                "$setOnInsert": {"id": pid, "created_at": stamp, "updated_at": stamp, "deleted_at": None},
            },
            upsert=True,
        )
    # Two confirmed ECG studies, both with ST elevation in the inferior leads (II, III, aVF).
    for n in (1, 2):
        db.ecg_studies.update_one(
            {"id": f"ecg_test_ste_{n}"},
            {
                "$set": {
                    "patient_id": STE_PATIENT_ID,
                    "owner_id": DEMO_USER_ID,
                    "review_status": "CLINICIAN_CONFIRMED",
                    "clinician_structured": {"st_grid": {"II": "STE", "III": "STE", "aVF": "STE"}},
                    "reviewed_at": stamp,
                    "created_at": f"2026-01-0{n}T00:00:00+00:00",
                    "deleted_at": None,
                },
                "$setOnInsert": {"id": f"ecg_test_ste_{n}"},
            },
            upsert=True,
        )
