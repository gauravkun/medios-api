"""MediOS backend integration tests (pytest)."""

import os
import io
import pytest
import requests

BASE_URL = os.environ.get("EXPO_PUBLIC_BACKEND_URL", "https://care-workflow-10.preview.emergentagent.com").rstrip("/")
DEMO_TOKEN = "medios-demo-session-token-2026"
AUTH = {"Authorization": f"Bearer {DEMO_TOKEN}"}
JSON = {"Content-Type": "application/json", **AUTH}


@pytest.fixture(scope="session")
def s():
    sess = requests.Session()
    return sess


# ---------------- Auth ----------------
def test_auth_me_with_demo_token(s):
    r = s.get(f"{BASE_URL}/api/auth/me", headers=AUTH, timeout=30)
    assert r.status_code == 200
    body = r.json()
    assert body["email"] == "demo@medios.app"
    assert body["plan"] == "PRO"
    assert body["user_id"] == "user_demodoctor01"


def test_auth_me_without_token_401(s):
    r = s.get(f"{BASE_URL}/api/auth/me", timeout=30)
    assert r.status_code == 401


def test_auth_google_invalid_token_rejected(s):
    r = s.post(f"{BASE_URL}/api/auth/google", json={"id_token": "not-a-real-token" * 3}, timeout=30)
    # 401 when GOOGLE_CLIENT_ID is configured, 503 when sign-in is not configured on the server.
    assert r.status_code in (401, 503)


# ---------------- Meta ----------------
def test_meta(s):
    r = s.get(f"{BASE_URL}/api/meta", headers=AUTH, timeout=30)
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body.get("departments"), list) and len(body["departments"]) > 0
    assert isinstance(body.get("encounter_types"), list) and len(body["encounter_types"]) > 0


# ---------------- Complaints library ----------------
def test_complaints_seeded_150_plus(s):
    r = s.get(f"{BASE_URL}/api/complaints", headers=AUTH, timeout=30)
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, list)
    assert len(data) >= 150, f"expected ~170, got {len(data)}"
    # question_schema exists
    with_schema = [c for c in data if c.get("question_schema")]
    assert len(with_schema) >= 150


def test_complaints_search_and_department(s):
    r = s.get(f"{BASE_URL}/api/complaints?search=fever", headers=AUTH, timeout=30)
    assert r.status_code == 200
    for c in r.json():
        assert "fever" in c["display_name"].lower()

    r2 = s.get(f"{BASE_URL}/api/complaints?department=Cardiology", headers=AUTH, timeout=30)
    assert r2.status_code == 200
    for c in r2.json():
        assert c["department"] == "Cardiology"


def test_custom_complaint(s):
    r = s.post(
        f"{BASE_URL}/api/complaints/custom",
        headers=JSON,
        json={"display_name": "TEST_custom_complaint", "department": "General Medicine"},
        timeout=30,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["display_name"] == "TEST_custom_complaint"
    assert body["is_custom"] is True


# ---------------- Patients ----------------
def test_list_patients_has_seeded_three(s):
    r = s.get(f"{BASE_URL}/api/patients", headers=AUTH, timeout=30)
    assert r.status_code == 200
    names = {p["first_name"] for p in r.json()}
    assert {"Rahul", "Priya", "Aarav"}.issubset(names)


def test_patient_search(s):
    r = s.get(f"{BASE_URL}/api/patients?search=Rahul", headers=AUTH, timeout=30)
    assert r.status_code == 200
    assert any(p["first_name"] == "Rahul" for p in r.json())


@pytest.fixture(scope="session")
def created_patient(s):
    payload = {
        "first_name": "TEST_John",
        "last_name": "TestPatient",
        "age": 40,
        "sex": "Male",
        "phone": "+919999999999",
    }
    r = s.post(f"{BASE_URL}/api/patients", headers=JSON, json=payload, timeout=30)
    assert r.status_code == 200
    p = r.json()
    assert p["id"] and p["patient_number"].startswith("P")
    return p


def test_get_patient_detail(s, created_patient):
    r = s.get(f"{BASE_URL}/api/patients/{created_patient['id']}", headers=AUTH, timeout=30)
    assert r.status_code == 200
    body = r.json()
    assert body["patient"]["id"] == created_patient["id"]
    for k in ("encounters", "documents", "medications", "attachments"):
        assert isinstance(body[k], list)


def test_patch_patient(s, created_patient):
    r = s.patch(
        f"{BASE_URL}/api/patients/{created_patient['id']}",
        headers=JSON,
        json={"first_name": "TEST_John", "phone": "+911111111111"},
        timeout=30,
    )
    assert r.status_code == 200
    assert r.json()["phone"] == "+911111111111"


# ---------------- Encounters ----------------
@pytest.fixture(scope="session")
def rahul_id(s):
    r = s.get(f"{BASE_URL}/api/patients", headers=AUTH, timeout=30)
    for p in r.json():
        if p["first_name"] == "Rahul":
            return p["id"]
    pytest.skip("Rahul patient not seeded")


@pytest.fixture(scope="session")
def encounter(s, rahul_id):
    r = s.post(
        f"{BASE_URL}/api/encounters",
        headers=JSON,
        json={"patient_id": rahul_id, "department": "General Medicine", "encounter_type": "OPD"},
        timeout=30,
    )
    assert r.status_code == 200
    return r.json()


def test_get_encounter(s, encounter):
    r = s.get(f"{BASE_URL}/api/encounters/{encounter['id']}", headers=AUTH, timeout=30)
    assert r.status_code == 200
    body = r.json()
    assert body["encounter"]["id"] == encounter["id"]
    assert body["patient"]["first_name"] == "Rahul"


def test_patch_encounter_autosave(s, encounter):
    # Attach a fever complaint with structured answers
    complaints_resp = s.get(f"{BASE_URL}/api/complaints?search=fever", headers=AUTH, timeout=30)
    fever = next((c for c in complaints_resp.json() if "fever" in c["display_name"].lower()), None)
    assert fever is not None
    fever_data = dict(fever)
    fever_data["answers"] = {"duration": "3 days", "onset": "gradual", "severity": 7}
    payload = {"complaints": [fever_data], "vitals": {"temperature": "102 F", "pulse": 96}}
    r = s.patch(f"{BASE_URL}/api/encounters/{encounter['id']}", headers=JSON, json=payload, timeout=30)
    assert r.status_code == 200
    e = r.json()
    assert len(e["complaints"]) == 1
    assert e["vitals"]["pulse"] == 96


# ---------------- Documents ----------------
def test_generate_chief_complaints_deterministic(s, encounter):
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": encounter["id"], "doc_type": "chief_complaints"},
        timeout=60,
    )
    assert r.status_code == 200
    d = r.json()
    assert d["type"] == "chief_complaints"
    assert d["ai_generated"] is False
    assert "fever" in d["content"].lower() or "Fever" in d["content"]


@pytest.fixture(scope="session")
def hopi_doc(s, encounter):
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": encounter["id"], "doc_type": "hopi"},
        timeout=120,
    )
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.ai
def test_generate_hopi_ai(hopi_doc):
    assert hopi_doc["ai_generated"] is True
    assert hopi_doc["provenance"]["model"] == "claude-sonnet-4-6"
    assert hopi_doc["provenance"]["generated_by"] == "AI_GENERATION"
    assert len(hopi_doc["content"]) > 40


@pytest.mark.ai
def test_hopi_no_fabrication(hopi_doc):
    """Clinical safety: AI must not fabricate negatives/findings not in structured data."""
    txt = hopi_doc["content"].lower()
    # Only structured data given: duration=3 days, onset=gradual, severity=7, temp 102F, pulse 96
    # It must NOT invent explicit negatives like "no cough", "no vomiting", "no chest pain"
    forbidden = ["no cough", "no vomiting", "no chest pain", "no diarrhea", "denies", "no shortness of breath"]
    hits = [f for f in forbidden if f in txt]
    assert not hits, f"AI fabricated negatives: {hits}\nContent: {hopi_doc['content']}"


@pytest.mark.ai
def test_list_documents(s, hopi_doc):
    r = s.get(f"{BASE_URL}/api/documents", headers=AUTH, timeout=30)
    assert r.status_code == 200
    assert any(d["id"] == hopi_doc["id"] for d in r.json())
    r2 = s.get(f"{BASE_URL}/api/documents?doc_type=hopi", headers=AUTH, timeout=30)
    assert r2.status_code == 200
    assert all(d["type"] == "hopi" for d in r2.json())


@pytest.mark.ai
def test_get_document(s, hopi_doc):
    r = s.get(f"{BASE_URL}/api/documents/{hopi_doc['id']}", headers=AUTH, timeout=30)
    assert r.status_code == 200
    assert r.json()["content"] == hopi_doc["content"]


@pytest.mark.ai
def test_edit_document(s, hopi_doc):
    r = s.patch(
        f"{BASE_URL}/api/documents/{hopi_doc['id']}",
        headers=JSON,
        json={"content": hopi_doc["content"] + "\n\nAddendum: TEST edit."},
        timeout=30,
    )
    assert r.status_code == 200
    d = r.json()
    assert "TEST edit" in d["content"]
    assert d["version"] == 2


@pytest.mark.ai
def test_document_pdf(s, hopi_doc):
    r = s.get(f"{BASE_URL}/api/documents/{hopi_doc['id']}/pdf", headers=AUTH, timeout=60)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content[:4] == b"%PDF"


# ---------------- Medication OCR ----------------
def _make_png(width=400, height=200, text_hint=True):
    """Create a minimal valid PNG with drawn text-like pattern (not blank)."""
    try:
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(img)
        draw.text((20, 30), "Rx", fill="black")
        draw.text((20, 70), "Paracetamol 500mg", fill="black")
        draw.text((20, 100), "1 tab TID x 5 days", fill="black")
        draw.text((20, 140), "Amoxicillin 250mg BD x 7d", fill="black")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        # Fallback: simple non-uniform PNG via pypng-like manual
        return None


@pytest.fixture(scope="session")
def uploaded_image(s):
    data = _make_png()
    if not data:
        pytest.skip("PIL not available")
    files = {"file": ("rx.png", data, "image/png")}
    r = s.post(f"{BASE_URL}/api/upload", headers=AUTH, files=files, timeout=60)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["content_type"].startswith("image/")
    return body


def test_upload_ok(uploaded_image):
    assert uploaded_image["id"]


@pytest.mark.ai
def test_ocr_extract(s, uploaded_image):
    r = s.post(
        f"{BASE_URL}/api/medications/extract", headers=JSON, json={"attachment_id": uploaded_image["id"]}, timeout=120
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "medications" in body
    assert isinstance(body["medications"], list)
    for m in body["medications"]:
        assert m.get("source") == "AI_OCR"
        assert "id" in m


@pytest.fixture(scope="session")
def uploaded_pdf(s):
    # Minimal PDF bytes
    pdf = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    files = {"file": ("test.pdf", pdf, "application/pdf")}
    r = s.post(f"{BASE_URL}/api/upload", headers=AUTH, files=files, timeout=30)
    assert r.status_code == 200
    return r.json()


def test_ocr_pdf_rejected_400(s, uploaded_pdf):
    r = s.post(
        f"{BASE_URL}/api/medications/extract", headers=JSON, json={"attachment_id": uploaded_pdf["id"]}, timeout=30
    )
    assert r.status_code == 400


def test_medications_confirm(s, rahul_id):
    payload = {
        "patient_id": rahul_id,
        "medications": [
            {
                "generic_name": "TEST_Paracetamol",
                "strength": "500mg",
                "frequency": "TID",
                "duration": "5d",
                "source": "AI_OCR",
            }
        ],
    }
    r = s.post(f"{BASE_URL}/api/medications/confirm", headers=JSON, json=payload, timeout=30)
    assert r.status_code == 200
    saved = r.json()["saved"]
    assert saved and saved[0]["generic_name"] == "TEST_Paracetamol"


# ---------------- Usage / Subscription ----------------
def test_usage(s):
    r = s.get(f"{BASE_URL}/api/usage", headers=AUTH, timeout=30)
    assert r.status_code == 200
    b = r.json()
    assert "usage" in b and "ai_limit" in b
    assert b["unlimited"] is True and b["ai_limit"] is None  # documents are unlimited (see TODO: usage limits)


def test_subscription(s):
    r = s.get(f"{BASE_URL}/api/subscription", headers=AUTH, timeout=30)
    assert r.status_code == 200
    b = r.json()
    assert b["current_plan"] == "PRO"
    assert len(b["plans"]) == 4


# ---------------- Dashboard ----------------
def test_dashboard(s):
    r = s.get(f"{BASE_URL}/api/dashboard", headers=AUTH, timeout=30)
    assert r.status_code == 200
    b = r.json()
    for k in ("today_patients", "pending_documentation", "recent_patients", "recent_documents", "stats"):
        assert k in b
    stats = b["stats"]
    assert stats["total_patients"] >= 3


# ---------------- Tenant isolation ----------------
def test_bad_token_401(s):
    r = s.get(f"{BASE_URL}/api/patients", headers={"Authorization": "Bearer invalid-token-xyz"}, timeout=30)
    assert r.status_code == 401
