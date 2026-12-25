"""Part 2 guard tests: collection count, referential integrity, tenant isolation, PHI.
Runs against an isolated throwaway database (<DB_NAME>_guardtest) — never touches app data.
Run: cd medios-api && python -m pytest tests/test_clinical_guards.py -q
"""

import asyncio
import os
import sys
import uuid

import pytest
from dotenv import load_dotenv
from pymongo import AsyncMongoClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), ".env"))

from app.clinical import schema, migrations, integrity, phi_guard  # noqa: E402
from app.clinical.access import ClinicalRepo, AccessDenied  # noqa: E402

TEST_DB = os.environ["DB_NAME"] + "_guardtest"
A = {"user_id": "doc_A"}
B = {"user_id": "doc_B"}


def run(coro_fn):
    test_db = f"{TEST_DB}_{uuid.uuid4().hex[:8]}"  # unique per test: safe under parallel workers

    async def wrapper():
        client = AsyncMongoClient(os.environ["MONGO_URL"])
        db = client[test_db]
        try:
            await migrations.apply(db)
            await db.patients.insert_one({"id": "pA", "owner_id": "doc_A", "name": "Ramesh Kumar"})
            await db.patients.insert_one({"id": "pB", "owner_id": "doc_B", "name": "Priya Sharma"})
            return await coro_fn(db)
        finally:
            await client.drop_database(test_db)
            await client.close()

    return asyncio.run(wrapper())


# ---------- 1. Collection count ----------
def test_collection_count_is_33_data_plus_1_bookkeeping():
    assert len(schema.DATA_COLLECTIONS) == 38
    assert len(schema.ALL_COLLECTIONS) == 39
    assert schema.CLINICAL_MIGRATIONS not in schema.DATA_COLLECTIONS
    assert set(schema.TENANT_COLLECTIONS) | set(schema.KNOWLEDGE_COLLECTIONS) | {schema.AUDIT_EVENTS} == set(
        schema.DATA_COLLECTIONS
    )
    assert not set(schema.TENANT_COLLECTIONS) & set(schema.KNOWLEDGE_COLLECTIONS)
    assert not set(schema.REUSED) & set(schema.ALL_COLLECTIONS)


def test_rollback_keeps_bookkeeping_and_reapply_creates_33():
    async def t(db):
        refused = await migrations.rollback(db)
        assert refused["status"] == "refused"  # seeded GM templates count as data
        rb = await migrations.rollback(db, confirm=True)
        assert rb["status"] == "rolled_back" and len(rb["dropped"]) == len(schema.DATA_COLLECTIONS)
        assert schema.CLINICAL_MIGRATIONS in await db.list_collection_names()
        res = await migrations.apply(db)
        assert res["status"] == "applied" and res["errors"] == [] and res["missing"] == []
        assert set(res["collections_created"]) <= set(schema.DATA_COLLECTIONS)
        print("reapply created", len(res["collections_created"]))
        assert (await migrations.status(db))["all_present"]
        assert await db.patients.count_documents({}) == 2  # reused data untouched

    run(t)


# ---------- 2. Referential integrity ----------
def test_references_enforced():
    async def t(db):
        repo = ClinicalRepo(db, A)
        with pytest.raises(integrity.IntegrityError):
            await repo.insert(schema.ENCOUNTER_FINDINGS, {"key": "chest_pain"})  # missing encounter_id
        with pytest.raises(integrity.IntegrityError):
            await repo.insert(schema.ENCOUNTER_FINDINGS, {"encounter_id": "nope", "key": "x"})
        with pytest.raises(integrity.IntegrityError):
            await repo.insert(schema.CLINICAL_ENCOUNTERS, {"patient_id": "pB"})  # other doctor's patient
        enc = await repo.insert(schema.CLINICAL_ENCOUNTERS, {"patient_id": "pA"})
        f = await repo.insert(schema.ENCOUNTER_FINDINGS, {"encounter_id": enc["id"], "key": "x", "state": None})
        assert f["state"] is None  # missing never coerced to negative
        assert await integrity.scan_orphans(db) == []
        await db[schema.ENCOUNTER_FINDINGS].insert_one({"id": "orph", "encounter_id": "ghost"})  # raw bypass
        assert any(o["id"] == "orph" for o in await integrity.scan_orphans(db))

    run(t)


# ---------- 3. Tenant isolation ----------
def test_tenant_isolation_reads_and_writes():
    async def t(db):
        ra, rb = ClinicalRepo(db, A), ClinicalRepo(db, B)
        enc = await ra.insert(schema.CLINICAL_ENCOUNTERS, {"patient_id": "pA", "owner_id": "doc_B"})
        assert enc["owner_id"] == "doc_A"  # client-supplied owner ignored
        assert await rb.get(schema.CLINICAL_ENCOUNTERS, enc["id"]) is None
        assert await rb.find(schema.CLINICAL_ENCOUNTERS, {"owner_id": "doc_A"}) == []
        with pytest.raises(AccessDenied):
            await rb.require_encounter(enc["id"])
        with pytest.raises(AccessDenied):
            await rb.update(schema.CLINICAL_ENCOUNTERS, enc["id"], {"status": "cancelled"})
        with pytest.raises(AccessDenied):
            await rb.delete(schema.CLINICAL_ENCOUNTERS, enc["id"])
        with pytest.raises(integrity.IntegrityError):  # B cannot attach data to A's encounter
            await rb.insert(schema.ENCOUNTER_VITALS, {"encounter_id": enc["id"], "vitals": []})
        assert await ra.update(schema.CLINICAL_ENCOUNTERS, enc["id"], {"status": "in_progress", "owner_id": "doc_B"})
        assert (await ra.get(schema.CLINICAL_ENCOUNTERS, enc["id"]))["owner_id"] == "doc_A"
        with pytest.raises(AccessDenied):
            ClinicalRepo(db, {})  # unauthenticated
        with pytest.raises(AccessDenied):
            await ra.find("patients")  # non-clinical collections not reachable
        assert await db[schema.AUDIT_EVENTS].count_documents({"actor_id": "doc_A"}) >= 2

    run(t)


def test_immutability_and_knowledge_permissions():
    async def t(db):
        ra = ClinicalRepo(db, A)
        enc = await ra.insert(schema.CLINICAL_ENCOUNTERS, {"patient_id": "pA"})
        a = await ra.insert(schema.AI_ASSESSMENTS, {"encounter_id": enc["id"], "version": 1})
        with pytest.raises(AccessDenied):
            await ra.update(schema.AI_ASSESSMENTS, a["id"], {"urgency": "emergency"})
        with pytest.raises(AccessDenied):
            await ra.insert(schema.DISEASES, {"key": "acs", "name": "ACS"})  # non-admin
        admin = ClinicalRepo(db, {"user_id": "admin"}, is_admin=True)
        await admin.insert(schema.DISEASES, {"key": "acs", "name": "Acute coronary syndrome"})
        assert len(await ra.find(schema.DISEASES)) == 1  # readable by all doctors

    run(t)


# ---------- 4. PHI enforcement ----------
@pytest.mark.parametrize(
    "text",
    [
        "Contact john.doe@mail.com",
        "Call +91 98765 43210",
        "SSN 123-45-6789",
        "Aadhaar 1234 5678 9012",
        "MRN: AB12345",
        "DOB 1980",
        "seen on 12/03/2024",
        "Patient name: Smith",
    ],
)
def test_phi_patterns_detected(text):
    assert phi_guard.scan_text(text)


def test_clean_guideline_text_passes():
    assert (
        phi_guard.scan_text(
            "In suspected ACS obtain a 12-lead ECG within 10 minutes; give aspirin 300 mg unless "
            "contraindicated (ESC 2023 guideline, class I)."
        )
        == []
    )


def test_phi_blocked_on_ingestion_and_embedding():
    async def t(db):
        admin = ClinicalRepo(db, {"user_id": "admin"}, is_admin=True)
        src = await admin.insert(schema.EVIDENCE_SOURCES, {"key": "esc_acs_2023", "title": "ESC ACS 2023"})
        doc = await admin.insert(schema.KNOWLEDGE_DOCUMENTS, {"source_id": src["id"], "title": "ACS"})
        with pytest.raises(phi_guard.PHIViolation):  # real stored patient name
            await admin.insert(
                schema.KNOWLEDGE_CHUNKS,
                {"document_id": doc["id"], "source_id": src["id"], "text": "Case: Ramesh presented with chest pain"},
            )
        with pytest.raises(phi_guard.PHIViolation):  # patient key on a knowledge doc
            await admin.insert(
                schema.KNOWLEDGE_CHUNKS,
                {"document_id": doc["id"], "source_id": src["id"], "text": "ok", "patient_id": "pA"},
            )
        clean = await admin.insert(
            schema.KNOWLEDGE_CHUNKS,
            {"document_id": doc["id"], "source_id": src["id"], "text": "Give aspirin 300 mg in suspected ACS."},
        )
        with pytest.raises(phi_guard.PHIViolation):  # PHI injected via update
            await admin.update(schema.KNOWLEDGE_CHUNKS, clean["id"], {"text": "MRN: X9981 follow up"})
        with pytest.raises(PermissionError):  # parent not approved yet
            await phi_guard.embedding_gate(db, clean)
        await admin.update(schema.KNOWLEDGE_DOCUMENTS, doc["id"], {"review_status": "approved"})
        await phi_guard.embedding_gate(db, clean)  # passes now
        with pytest.raises(phi_guard.PHIViolation):
            await phi_guard.embedding_gate(db, {**clean, "text": "Priya Sharma, 45F"})

    run(t)
