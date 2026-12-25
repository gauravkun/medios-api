"""MediOS iteration-2 additive backend tests (form-schemas, history/exam/specialty
persistence, examination AI doc, prescription doc + PDF, manual medications,
discharge_summary regression)."""

import os
import pytest
import requests

BASE_URL = os.environ.get("EXPO_PUBLIC_BACKEND_URL", "https://care-workflow-10.preview.emergentagent.com").rstrip("/")
TOKEN = "medios-demo-session-token-2026"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
JSON = {"Content-Type": "application/json", **AUTH}


@pytest.fixture(scope="module")
def s():
    return requests.Session()


@pytest.fixture(scope="module")
def rahul_id(s):
    r = s.get(f"{BASE_URL}/api/patients", headers=AUTH, timeout=30)
    assert r.status_code == 200
    for p in r.json():
        if p["first_name"] == "Rahul":
            return p["id"]
    pytest.skip("Rahul not seeded")


@pytest.fixture(scope="module")
def aarav_id(s):
    r = s.get(f"{BASE_URL}/api/patients", headers=AUTH, timeout=30)
    assert r.status_code == 200
    for p in r.json():
        if p["first_name"] == "Aarav":
            return p["id"]
    pytest.skip("Aarav not seeded")


# ---------------- Form schemas ----------------
def test_form_schemas_has_four_keys(s):
    r = s.get(f"{BASE_URL}/api/form-schemas", headers=AUTH, timeout=30)
    assert r.status_code == 200
    body = r.json()
    for key in ("history", "examination", "pediatrics", "obstetrics"):
        assert key in body, f"missing schema key: {key}"
        schema = body[key]
        assert "sections" in schema
        assert isinstance(schema["sections"], list) and len(schema["sections"]) > 0
        for sec in schema["sections"]:
            assert "fields" in sec and isinstance(sec["fields"], list)
            for f in sec["fields"]:
                assert "id" in f and "label" in f and "type" in f


def test_form_schemas_requires_auth(s):
    r = s.get(f"{BASE_URL}/api/form-schemas", timeout=30)
    assert r.status_code == 401


# ---------------- Encounter roundtrip: history / examination / specialty ----------------
@pytest.fixture(scope="module")
def enc_general(s, rahul_id):
    r = s.post(
        f"{BASE_URL}/api/encounters",
        headers=JSON,
        json={"patient_id": rahul_id, "department": "General Medicine", "encounter_type": "OPD"},
        timeout=30,
    )
    assert r.status_code == 200
    return r.json()


def test_patch_history_exam_specialty_roundtrip(s, enc_general):
    payload = {
        "history": {
            "smoking": "Never",
            "alcohol": "Occasional",
            "past_medical": ["Hypertension"],
            "allergies_note": "NKDA",
        },
        "examination": {
            "general": "Alert, well-oriented",
            "cardiovascular": "S1S2 normal, no murmurs",
            "respiratory": "Clear bilateral air entry",
        },
        "specialty": {"gestational_age": "32 weeks", "gravida": 2, "para": 1},
        "vitals": {"pulse": 82, "bp": "120/80", "temperature": "98.6 F"},
    }
    r = s.patch(f"{BASE_URL}/api/encounters/{enc_general['id']}", headers=JSON, json=payload, timeout=30)
    assert r.status_code == 200
    # Round-trip via GET
    g = s.get(f"{BASE_URL}/api/encounters/{enc_general['id']}", headers=AUTH, timeout=30)
    assert g.status_code == 200
    e = g.json()["encounter"]
    assert e["history"]["smoking"] == "Never"
    assert "Hypertension" in e["history"]["past_medical"]
    assert e["examination"]["cardiovascular"].startswith("S1S2")
    assert e["specialty"]["gravida"] == 2
    assert e["vitals"]["pulse"] == 82


# ---------------- Examination AI doc ----------------
@pytest.mark.ai
def test_generate_examination_success(s, enc_general):
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": enc_general["id"], "doc_type": "examination"},
        timeout=180,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["type"] == "examination"
    assert d["ai_generated"] is True
    assert d["provenance"]["model"] == "claude-sonnet-4-6"
    txt = d["content"].lower()
    # Non-fabrication: undocumented systems (GI, CNS, MSK) should NOT be described as normal
    forbidden = [
        "abdomen soft, non-tender",
        "cns intact",
        "no focal deficit",
        "musculoskeletal exam normal",
        "no organomegaly",
        "bowel sounds normal",
    ]
    hits = [f for f in forbidden if f in txt]
    assert not hits, f"AI fabricated normals for undocumented systems: {hits}"


@pytest.fixture(scope="module")
def enc_blank(s, rahul_id):
    r = s.post(
        f"{BASE_URL}/api/encounters",
        headers=JSON,
        json={"patient_id": rahul_id, "department": "General Medicine", "encounter_type": "OPD"},
        timeout=30,
    )
    assert r.status_code == 200
    return r.json()


def test_generate_examination_400_when_blank(s, enc_blank):
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": enc_blank["id"], "doc_type": "examination"},
        timeout=60,
    )
    assert r.status_code == 400
    assert (
        "no examination" in r.json().get("detail", "").lower()
        or "not documented" in r.json().get("detail", "").lower()
        or "no exam" in r.json().get("detail", "").lower()
    )


# ---------------- Prescription doc + PDF ----------------
@pytest.fixture(scope="module")
def rx_ready_patient(s):
    payload = {"first_name": "TEST_Rx", "last_name": "Patient", "age": 45, "sex": "Male", "phone": "+911111100001"}
    r = s.post(f"{BASE_URL}/api/patients", headers=JSON, json=payload, timeout=30)
    assert r.status_code == 200
    return r.json()


def test_prescription_400_when_no_meds(s, rx_ready_patient):
    enc = s.post(
        f"{BASE_URL}/api/encounters", headers=JSON, json={"patient_id": rx_ready_patient["id"]}, timeout=30
    ).json()
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": enc["id"], "doc_type": "prescription"},
        timeout=30,
    )
    assert r.status_code == 400
    assert "medication" in r.json().get("detail", "").lower()


def test_manual_med_confirm_and_appears_on_patient(s, rx_ready_patient):
    med = {
        "generic_name": "TEST_Amlodipine",
        "brand_name": "TEST_Amlodac",
        "strength": "5 mg",
        "route": "PO",
        "frequency": "OD",
        "duration": "30d",
        "indication": "HTN",
        "source": "DOCTOR",
    }
    r = s.post(
        f"{BASE_URL}/api/medications/confirm",
        headers=JSON,
        json={"patient_id": rx_ready_patient["id"], "medications": [med]},
        timeout=30,
    )
    assert r.status_code == 200
    saved = r.json()["saved"]
    assert saved and saved[0]["source"] == "DOCTOR"
    assert saved[0]["generic_name"] == "TEST_Amlodipine"
    # Verify shows in patient detail medications
    pdet = s.get(f"{BASE_URL}/api/patients/{rx_ready_patient['id']}", headers=AUTH, timeout=30)
    assert pdet.status_code == 200
    meds = pdet.json()["medications"]
    assert any(m["generic_name"] == "TEST_Amlodipine" and m["source"] == "DOCTOR" for m in meds), (
        f"Manual med not found: {meds}"
    )


@pytest.fixture(scope="module")
def rx_doc(s, rx_ready_patient):
    # ensure a med exists
    med = {
        "generic_name": "TEST_Metformin",
        "strength": "500 mg",
        "route": "PO",
        "frequency": "BD",
        "duration": "30d",
        "source": "DOCTOR",
    }
    s.post(
        f"{BASE_URL}/api/medications/confirm",
        headers=JSON,
        json={"patient_id": rx_ready_patient["id"], "medications": [med]},
        timeout=30,
    )
    enc = s.post(
        f"{BASE_URL}/api/encounters", headers=JSON, json={"patient_id": rx_ready_patient["id"]}, timeout=30
    ).json()
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": enc["id"], "doc_type": "prescription"},
        timeout=60,
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_prescription_document_shape(rx_doc):
    assert rx_doc["type"] == "prescription"
    assert rx_doc["ai_generated"] is False
    assert isinstance(rx_doc.get("medications"), list) and len(rx_doc["medications"]) >= 1
    assert "Rx" in rx_doc["content"]
    assert "TEST_Metformin" in rx_doc["content"]


def test_prescription_pdf(s, rx_doc):
    r = s.get(f"{BASE_URL}/api/documents/{rx_doc['id']}/pdf", headers=AUTH, timeout=60)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content[:4] == b"%PDF"
    # Rx PDF should be a reasonable size (has table)
    assert len(r.content) > 1500


# ---------------- Pediatric encounter creation ----------------
def test_create_pediatric_encounter(s, aarav_id):
    r = s.post(
        f"{BASE_URL}/api/encounters",
        headers=JSON,
        json={"patient_id": aarav_id, "department": "Pediatrics", "encounter_type": "Pediatric"},
        timeout=30,
    )
    assert r.status_code == 200
    e = r.json()
    assert e["department"] == "Pediatrics"
    assert e["encounter_type"] == "Pediatric"
    # Save pediatric specialty fields and roundtrip
    peds = {"birth_weight": "3.1 kg", "immunization_status": "Up to date", "feeding": "Breastfed"}
    p = s.patch(f"{BASE_URL}/api/encounters/{e['id']}", headers=JSON, json={"specialty": peds}, timeout=30)
    assert p.status_code == 200
    got = s.get(f"{BASE_URL}/api/encounters/{e['id']}", headers=AUTH, timeout=30).json()
    assert got["encounter"]["specialty"]["birth_weight"] == "3.1 kg"


# ---------------- Regression: discharge_summary still works ----------------
@pytest.mark.ai
def test_discharge_summary_regression(s, enc_general):
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": enc_general["id"], "doc_type": "discharge_summary"},
        timeout=180,
    )
    assert r.status_code == 200
    d = r.json()
    assert d["type"] == "discharge_summary"
    assert d["ai_generated"] is True
    assert len(d["content"]) > 40
