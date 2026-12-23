"""MediOS iteration-3 backend tests: cardio adaptive engine + ECG intelligence.

Focus areas (per review request):
- GET /api/cardio/presentations returns 5 canonical presentations
- GET /api/cardio/schema/{pid} returns presentation-specific + shared sections
  with priority + conditional field metadata
- PATCH /api/encounters/{id} persists cardio {presentation, answers} and
  round-trips via GET
- POST /api/documents/generate doc_type=cardiovascular_history: 400 without
  presentation; success with UPPERCASE headings and no fabricated negatives
- ECG: upload -> analyze returns structured JSON, review_status pending,
  non-fabrication on crude image (LIMITED/NON_DIAGNOSTIC + null measurements)
- POST /api/ecg/analyze on non-image attachment returns 400
- GET /api/ecg list + GET /api/ecg/{id} single
- PATCH /api/ecg/{id}/review preserves ai_interpretation, updates
  clinician_interpretation + review_status
- cardiovascular_history includes clinician-approved ECG interpretation
- Regression: hopi, examination, prescription, chief_complaints still work
"""

import base64
import io
import os
import re

import pytest
import requests

BASE_URL = os.environ["EXPO_PUBLIC_BACKEND_URL"].rstrip("/")
TOKEN = "medios-demo-session-token-2026"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
JSON = {"Content-Type": "application/json", **AUTH}

CARDIO_PIDS = {"chest_pain", "dyspnea", "palpitations", "syncope", "heart_failure"}
SHARED_SECTION_NAMES = {
    "Functional capacity",
    "Cardiovascular risk factors",
    "Known cardiac disease & procedures",
    "Cardiac medications & exposures",
    "Family history",
}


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
def enc(s, rahul_id):
    r = s.post(
        f"{BASE_URL}/api/encounters",
        headers=JSON,
        json={"patient_id": rahul_id, "department": "Cardiology", "encounter_type": "OPD"},
        timeout=30,
    )
    assert r.status_code == 200
    return r.json()


# ---------------- Cardio presentations & schema ----------------
def test_cardio_presentations_five(s):
    r = s.get(f"{BASE_URL}/api/cardio/presentations", headers=AUTH, timeout=30)
    assert r.status_code == 200
    body = r.json()
    ids = {p["id"] for p in body}
    assert ids == CARDIO_PIDS, f"unexpected presentations: {ids}"
    for p in body:
        assert p["display_name"] and p["icon"]


def test_cardio_schema_chest_pain_structure(s):
    r = s.get(f"{BASE_URL}/api/cardio/schema/chest_pain", headers=AUTH, timeout=30)
    assert r.status_code == 200
    schema = r.json()
    assert schema["id"] == "chest_pain"
    sec_names = {s["name"] for s in schema["sections"]}
    # presentation-specific
    for expected in ("Onset & timing", "Character & site", "Provocation & relief", "Associated symptoms", "Red flags"):
        assert expected in sec_names, f"missing chest_pain section: {expected}"
    # shared
    for expected in SHARED_SECTION_NAMES:
        assert expected in sec_names, f"missing shared section: {expected}"
    # priority + conditional metadata on fields
    priorities_seen = set()
    conditional_found = False
    for sec in schema["sections"]:
        for f in sec["fields"]:
            assert "id" in f and "label" in f and "type" in f
            priorities_seen.add(f.get("priority"))
            if "conditional" in f:
                conditional_found = True
                assert "field" in f["conditional"] and "in" in f["conditional"]
    assert "HIGH_RISK" in priorities_seen
    assert "CORE" in priorities_seen
    assert conditional_found, "no conditional field found in chest_pain schema"


def test_cardio_schema_unknown_404(s):
    r = s.get(f"{BASE_URL}/api/cardio/schema/nonsense", headers=AUTH, timeout=30)
    assert r.status_code == 404


# ---------------- Encounter cardio roundtrip ----------------
def test_patch_encounter_cardio_roundtrip(s, enc):
    payload = {
        "cardio": {
            "presentation": "chest_pain",
            "answers": {
                "duration": "2 hours",
                "onset": "Sudden",
                "character": ["Pressure", "Tightness"],
                "triggers": ["Exertion"],
                "exertion_threshold": "Minimal",
                "rest_pain": "Yes",
                "risk_factors": ["Hypertension", "Current smoker"],
            },
        }
    }
    r = s.patch(f"{BASE_URL}/api/encounters/{enc['id']}", headers=JSON, json=payload, timeout=30)
    assert r.status_code == 200
    g = s.get(f"{BASE_URL}/api/encounters/{enc['id']}", headers=AUTH, timeout=30)
    assert g.status_code == 200
    e = g.json()["encounter"]
    assert e["cardio"]["presentation"] == "chest_pain"
    assert e["cardio"]["answers"]["onset"] == "Sudden"
    assert "Pressure" in e["cardio"]["answers"]["character"]
    assert e["cardio"]["answers"]["rest_pain"] == "Yes"


# ---------------- Cardiovascular history generation ----------------
def test_generate_cardio_history_400_without_presentation(s, rahul_id):
    fresh = s.post(
        f"{BASE_URL}/api/encounters",
        headers=JSON,
        json={"patient_id": rahul_id, "department": "Cardiology", "encounter_type": "OPD"},
        timeout=30,
    ).json()
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": fresh["id"], "doc_type": "cardiovascular_history"},
        timeout=60,
    )
    assert r.status_code == 400
    assert "presentation" in r.json().get("detail", "").lower()


@pytest.mark.ai
def test_generate_cardio_history_success_uppercase_no_fabrication(s, enc):
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": enc["id"], "doc_type": "cardiovascular_history"},
        timeout=180,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["type"] == "cardiovascular_history"
    assert d["ai_generated"] is True
    content = d["content"]
    # At least one UPPERCASE heading present (e.g. HISTORY OF PRESENTING ILLNESS,
    # RISK FACTORS, CARDIAC MEDICATIONS, FAMILY HISTORY, or similar)
    uppercase_headings = re.findall(r"(?m)^([A-Z][A-Z /&-]{4,})$", content)
    assert uppercase_headings, f"no UPPERCASE section headings found in:\n{content[:500]}"
    lower = content.lower()
    # Non-fabrication: we did NOT document family history / dyspnea / palpitations /
    # syncope / diabetes — assert AI does not fabricate positive negatives about them
    forbidden = [
        "no family history of premature coronary disease",
        "denies dyspnea",
        "denies palpitations",
        "denies syncope",
        "no history of diabetes",
        "non-smoker",
    ]
    hits = [f for f in forbidden if f in lower]
    assert not hits, f"fabricated negatives: {hits}"


# ---------------- ECG: upload + analyze ----------------
def _make_png_bytes():
    """Return a tiny synthetic PNG (16x16 gradient) as bytes.

    Use PIL if present, else a hand-crafted minimal PNG."""
    try:
        from PIL import Image

        im = Image.new("RGB", (32, 32))
        for x in range(32):
            for y in range(32):
                im.putpixel((x, y), ((x * 8) % 256, (y * 8) % 256, ((x + y) * 4) % 256))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        # 1x1 red PNG
        return base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg=="
        )


@pytest.fixture(scope="module")
def attachment_id(s):
    png = _make_png_bytes()
    files = {"file": ("test_ecg.png", png, "image/png")}
    r = s.post(f"{BASE_URL}/api/upload", headers=AUTH, files=files, timeout=60)
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.fixture(scope="module")
def pdf_attachment_id(s):
    # Minimal PDF header — server should reject for ECG analyze
    pdf_bytes = b"%PDF-1.4\n%stub\n"
    files = {"file": ("stub.pdf", pdf_bytes, "application/pdf")}
    r = s.post(f"{BASE_URL}/api/upload", headers=AUTH, files=files, timeout=60)
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.fixture(scope="module")
def ecg_study(s, attachment_id, rahul_id, enc):
    r = s.post(
        f"{BASE_URL}/api/ecg/analyze",
        headers=JSON,
        json={"attachment_id": attachment_id, "patient_id": rahul_id, "encounter_id": enc["id"]},
        timeout=180,
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_ecg_analyze_shape_and_no_fabrication(ecg_study):
    ai = ecg_study.get("ai_interpretation") or {}
    assert ecg_study["review_status"] == "CLINICIAN_REVIEW_PENDING"
    assert ecg_study["clinician_interpretation"] is None
    assert "quality" in ai and "grade" in ai["quality"]
    # crude synthetic image must not be graded GOOD/ACCEPTABLE
    assert ai["quality"]["grade"] in ("LIMITED", "NON_DIAGNOSTIC"), (
        f"unexpected quality grade on synthetic image: {ai['quality']['grade']}"
    )
    # Non-fabrication: measurements must be null on unreadable ECG
    for key in ("rate_bpm", "pr_ms", "qrs_ms", "qt_ms", "qtc_ms"):
        assert ai.get(key) in (None, 0) or ai.get(key) is None, (
            f"fabricated measurement {key}={ai.get(key)} on unreadable image"
        )
        # Stricter: must be exactly None (spec says null when unreadable)
        assert ai.get(key) is None, f"fabricated {key}={ai.get(key)}"
    assert ai.get("confidence") in ("LOW", "MODERATE")
    assert isinstance(ai.get("limitations"), list) and len(ai["limitations"]) > 0
    assert isinstance(ai.get("urgent_flags"), list)


def test_ecg_analyze_rejects_non_image(s, pdf_attachment_id, rahul_id):
    r = s.post(
        f"{BASE_URL}/api/ecg/analyze",
        headers=JSON,
        json={"attachment_id": pdf_attachment_id, "patient_id": rahul_id},
        timeout=60,
    )
    assert r.status_code == 400
    assert "image" in r.json().get("detail", "").lower()


def test_ecg_list_and_get(s, ecg_study, rahul_id):
    lst = s.get(f"{BASE_URL}/api/ecg?patient_id={rahul_id}", headers=AUTH, timeout=30)
    assert lst.status_code == 200
    items = lst.json()
    assert any(i["id"] == ecg_study["id"] for i in items)
    one = s.get(f"{BASE_URL}/api/ecg/{ecg_study['id']}", headers=AUTH, timeout=30)
    assert one.status_code == 200
    assert one.json()["id"] == ecg_study["id"]


def test_ecg_review_preserves_ai(s, ecg_study):
    original_ai = ecg_study["ai_interpretation"]
    r = s.patch(
        f"{BASE_URL}/api/ecg/{ecg_study['id']}/review",
        headers=JSON,
        json={
            "clinician_interpretation": "Reviewed: normal sinus rhythm, no acute changes.",
            "review_status": "CLINICIAN_CONFIRMED",
        },
        timeout=30,
    )
    assert r.status_code == 200
    updated = r.json()
    assert updated["review_status"] == "CLINICIAN_CONFIRMED"
    assert updated["clinician_interpretation"].startswith("Reviewed:")
    # ai_interpretation preserved unchanged
    assert updated["ai_interpretation"] == original_ai


@pytest.mark.ai
def test_cardio_history_includes_approved_ecg(s, enc):
    # ECG for this encounter is already CLINICIAN_CONFIRMED via previous test.
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": enc["id"], "doc_type": "cardiovascular_history"},
        timeout=180,
    )
    assert r.status_code == 200, r.text
    content = r.json()["content"].lower()
    # Should reference ECG in some form (heading or clinician note text)
    assert "ecg" in content or "sinus rhythm" in content or "normal sinus" in content, (
        "cardio history did not incorporate clinician-approved ECG"
    )


# ---------------- Regression on existing generate types ----------------
@pytest.fixture(scope="module")
def enc_regression(s, rahul_id):
    r = s.post(
        f"{BASE_URL}/api/encounters",
        headers=JSON,
        json={"patient_id": rahul_id, "department": "General Medicine", "encounter_type": "OPD"},
        timeout=30,
    ).json()
    complaint = {
        "complaints": [
            {
                "id": "chest_pain",
                "name": "Chest pain",
                "instance_id": "c1",
                "duration": "2 hours",
                "severity": 7,
                "onset": "Sudden",
            }
        ]
    }
    s.patch(
        f"{BASE_URL}/api/encounters/{r['id']}",
        headers=JSON,
        json={
            "complaints": complaint["complaints"],
            "history": {"smoking": "Never", "past_medical": ["Hypertension"]},
            "examination": {"cardiovascular": "S1S2 normal, no murmurs"},
            "vitals": {"pulse": 82, "bp": "120/80"},
        },
        timeout=30,
    )
    return r


def test_regression_generate_chief_complaints(s, enc_regression):
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": enc_regression["id"], "doc_type": "chief_complaints"},
        timeout=60,
    )
    assert r.status_code == 200
    assert r.json()["type"] == "chief_complaints"


@pytest.mark.ai
def test_regression_generate_hopi(s, enc_regression):
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": enc_regression["id"], "doc_type": "hopi"},
        timeout=180,
    )
    assert r.status_code == 200
    assert r.json()["ai_generated"] is True


@pytest.mark.ai
def test_regression_generate_examination(s, enc_regression):
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": enc_regression["id"], "doc_type": "examination"},
        timeout=180,
    )
    assert r.status_code == 200
    assert r.json()["ai_generated"] is True


def test_regression_generate_prescription(s, rahul_id):
    med = {
        "generic_name": "TEST_Aspirin",
        "strength": "75 mg",
        "route": "PO",
        "frequency": "OD",
        "duration": "30d",
        "source": "DOCTOR",
    }
    s.post(
        f"{BASE_URL}/api/medications/confirm",
        headers=JSON,
        json={"patient_id": rahul_id, "medications": [med]},
        timeout=30,
    )
    e = s.post(f"{BASE_URL}/api/encounters", headers=JSON, json={"patient_id": rahul_id}, timeout=30).json()
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": e["id"], "doc_type": "prescription"},
        timeout=60,
    )
    assert r.status_code == 200
    assert r.json()["type"] == "prescription"
