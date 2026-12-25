"""Iteration-4: ECG rework — 3-pass AI consensus, clinician-structured ECG, regressions.

Covers:
- Unit: cardio_data.merge_ecg_passes (majority rhythm, union STE, disagreement flag)
- Unit: cardio_data.render_structured_ecg_note (deterministic note, territory)
- API: POST /api/ecg/analyze returns consensus object (slow: 3 vision passes)
- API: GET /api/ecg/{id} includes consensus + clinician_structured
- API: PATCH /api/ecg/{id}/structured -> CLINICIAN_CONFIRMED + rendered note
- API: PATCH /api/ecg/{id}/review still works; POST /api/ecg/{id}/compare still works
- Regression: patients, encounters, documents/generate, medications/extract
"""

import io
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from app.data import cardio_data  # noqa: E402

BASE_URL = os.environ["EXPO_PUBLIC_BACKEND_URL"].rstrip("/")
AUTH = {"Authorization": "Bearer medios-demo-session-token-2026"}
JSON = {"Content-Type": "application/json", **AUTH}


# ---------------- helpers ----------------
def _ecg_png():
    """Synthetic 12-lead ECG (4x3 layout) on pink grid, ST elevation drawn in II, III, aVF."""
    from PIL import Image, ImageDraw

    W, H = 1500, 700
    im = Image.new("RGB", (W, H), (255, 240, 240))
    d = ImageDraw.Draw(im)
    for x in range(0, W, 10):
        d.line([(x, 0), (x, H)], fill=(250, 200, 200) if x % 50 else (240, 150, 150), width=1)
    for y in range(0, H, 10):
        d.line([(0, y), (W, y)], fill=(250, 200, 200) if y % 50 else (240, 150, 150), width=1)
    layout = [["I", "aVR", "V1", "V4"], ["II", "aVL", "V2", "V5"], ["III", "aVF", "V3", "V6"]]
    ste = {"II", "III", "aVF"}
    std = {"aVL", "I"}
    colw, rowh = W // 4, 200
    for r, row in enumerate(layout):
        for c, lead in enumerate(row):
            x0, base = c * colw + 10, 80 + r * rowh
            d.text((x0 + 5, base - 60), lead, fill=(0, 0, 0))
            pts = []
            for beat in range(3):
                bx = x0 + 20 + beat * 120
                st = -18 if lead in ste else (10 if lead in std else 0)
                pts += [
                    (bx, base),
                    (bx + 10, base - 6),
                    (bx + 20, base),
                    (bx + 30, base),
                    (bx + 34, base + 8),
                    (bx + 40, base - 60),
                    (bx + 46, base + 15),
                    (bx + 50, base + st),
                    (bx + 65, base + st - 4),
                    (bx + 80, base - 16 + st // 2),
                    (bx + 95, base),
                    (bx + 120, base),
                ]
            d.line(pts, fill=(0, 0, 0), width=2)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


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


@pytest.fixture(scope="module")
def ecg_study(s, rahul_id, enc):
    files = {"file": ("TEST_ecg_inferior.png", _ecg_png(), "image/png")}
    up = s.post(f"{BASE_URL}/api/upload", headers=AUTH, files=files, timeout=60)
    assert up.status_code == 200, up.text
    r = s.post(
        f"{BASE_URL}/api/ecg/analyze",
        headers=JSON,
        json={"attachment_id": up.json()["id"], "patient_id": rahul_id, "encounter_id": enc["id"]},
        timeout=180,
    )
    assert r.status_code == 200, r.text
    return r.json()


# ---------------- Unit: consensus merge ----------------
def _p(rhythm, ste=None, conf="MODERATE"):
    return {"rhythm": rhythm, "confidence": conf, "ischemia": {"st_elevation_leads": ste or [], "assessable": True}}


def test_merge_unanimous_no_disagreement():
    prim, meta = cardio_data.merge_ecg_passes([_p("Sinus rhythm"), _p("Normal sinus rhythm"), _p("sinus rhythm")])
    assert meta["passes"] == 3 and meta["rhythm_agreement"] == "unanimous"
    assert meta["disagreement"] is False


def test_merge_majority_rhythm_union_ste_flags_disagreement():
    prim, meta = cardio_data.merge_ecg_passes(
        [_p("Sinus rhythm", ["II", "III"]), _p("Sinus rhythm", ["III", "aVF"]), _p("Atrial fibrillation")]
    )
    assert meta["rhythm_agreement"] == "majority"
    assert "sinus" in prim["rhythm"].lower()
    assert prim["ischemia"]["st_elevation_leads"] == ["II", "III", "aVF"]  # union, lead-ordered
    assert meta["ste_leads_votes"] == {"II": 1, "III": 2, "aVF": 1}
    assert meta["disagreement"] is True and "disagreed" in meta["note"]


def test_merge_split_rhythm():
    _, meta = cardio_data.merge_ecg_passes([_p("Sinus rhythm"), _p("Atrial fibrillation"), _p("Atrial flutter")])
    assert meta["rhythm_agreement"] == "split" and meta["disagreement"] is True


def test_merge_empty_and_single():
    assert cardio_data.merge_ecg_passes([]) == (None, {"passes": 0})
    prim, meta = cardio_data.merge_ecg_passes([_p("Sinus")])
    assert meta == {"passes": 1, "rhythm_agreement": "single", "disagreement": False}


def test_render_structured_note_inferior_territory():
    note = cardio_data.render_structured_ecg_note(
        {
            "rate_bpm": 78,
            "rhythm": "Sinus rhythm",
            "axis": "Normal",
            "st_grid": {"II": "STE", "III": "STE", "aVF": "STE", "aVL": "STD", "V2": "TINV", "I": "ISO"},
        }
    )
    assert "ST elevation: II, III, aVF (Inferior territory)" in note
    assert "ST depression: aVL" in note and "T-wave inversion: V2" in note
    assert "Conduction" not in note and "IMPRESSION" not in note  # blanks omitted


# ---------------- API: analyze consensus ----------------
@pytest.mark.ai
def test_ecg_analyze_returns_consensus(ecg_study):
    st = ecg_study
    for k in ("id", "ai_interpretation", "consensus", "suggested_history", "review_status"):
        assert k in st, k
    c = st["consensus"]
    print("CONSENSUS:", c)
    print("AI rhythm:", st["ai_interpretation"].get("rhythm"), "| ischemia:", st["ai_interpretation"].get("ischemia"))
    assert c["passes"] >= 2, f"expected multi-pass consensus, got {c}"
    for k in ("rhythm_agreement", "disagreement", "note", "ste_leads_votes"):
        assert k in c, k
    assert isinstance(c["disagreement"], bool)
    assert st["review_status"] == "CLINICIAN_REVIEW_PENDING"
    assert st["clinician_structured"] is None
    assert st["analysis_version"] == "2.0-consensus"
    # union contract: every voted STE lead appears in final interpretation
    final_ste = (st["ai_interpretation"].get("ischemia") or {}).get("st_elevation_leads") or []
    for lead in c["ste_leads_votes"]:
        assert lead in final_ste
    # safety net: STE present -> urgent flag
    if final_ste:
        assert any("st elevation" in f.lower() for f in st["ai_interpretation"].get("urgent_flags", []))


def test_ecg_get_includes_consensus(s, ecg_study):
    r = s.get(f"{BASE_URL}/api/ecg/{ecg_study['id']}", headers=AUTH, timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert "_id" not in d
    assert d["consensus"] == ecg_study["consensus"]
    assert "clinician_structured" in d


def test_ecg_get_404(s):
    assert s.get(f"{BASE_URL}/api/ecg/does-not-exist", headers=AUTH, timeout=30).status_code == 404


# ---------------- API: structured entry ----------------
def test_ecg_structured_patch_confirms_and_renders(s, ecg_study):
    body = {
        "rate_bpm": 78,
        "rhythm": "Sinus rhythm",
        "regularity": "Regular",
        "axis": "Normal",
        "pr_ms": 160,
        "qrs_ms": 90,
        "qtc_ms": 420,
        "st_grid": {"II": "STE", "III": "STE", "aVF": "STE", "aVL": "STD"},
        "conduction": "No block",
        "impression": "TEST_ Acute inferior STEMI",
    }
    r = s.patch(f"{BASE_URL}/api/ecg/{ecg_study['id']}/structured", headers=JSON, json=body, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    print("NOTE:\n", d["clinician_interpretation"])
    assert d["review_status"] == "CLINICIAN_CONFIRMED"
    assert "ST elevation: II, III, aVF (Inferior territory)" in d["clinician_interpretation"]
    assert "ST depression: aVL" in d["clinician_interpretation"]
    assert d["clinician_structured"]["st_grid"]["aVF"] == "STE"
    assert d["clinician_structured"]["rhythm"] == "Sinus rhythm"
    assert d["ai_interpretation"] == ecg_study["ai_interpretation"]  # AI read preserved
    g = s.get(f"{BASE_URL}/api/ecg/{ecg_study['id']}", headers=AUTH, timeout=30).json()
    assert g["clinician_structured"]["qtc_ms"] == 420
    assert g["review_status"] == "CLINICIAN_CONFIRMED"


def test_ecg_structured_int_values_render_without_decimal(s, ecg_study):
    g = s.get(f"{BASE_URL}/api/ecg/{ecg_study['id']}", headers=AUTH, timeout=30).json()
    note = g["clinician_interpretation"]
    assert "Rate: 78 bpm" in note, f"rate renders as float? note={note!r}"


def test_ecg_structured_404(s):
    r = s.patch(f"{BASE_URL}/api/ecg/nope/structured", headers=JSON, json={"rhythm": "x"}, timeout=30)
    assert r.status_code == 404


# ---------------- API: review + compare regression ----------------
def test_ecg_review_still_works(s, ecg_study):
    r = s.patch(
        f"{BASE_URL}/api/ecg/{ecg_study['id']}/review",
        headers=JSON,
        json={"clinician_interpretation": "TEST_ edited read", "review_status": "CLINICIAN_EDITED"},
        timeout=30,
    )
    assert r.status_code == 200
    d = r.json()
    assert d["review_status"] == "CLINICIAN_EDITED" and d["clinician_interpretation"] == "TEST_ edited read"


@pytest.mark.ai
def test_ecg_compare_still_works(s, ecg_study):
    r = s.post(f"{BASE_URL}/api/ecg/{ecg_study['id']}/compare", headers=AUTH, timeout=120)
    assert r.status_code == 200, r.text
    d = r.json()
    assert "available" in d
    if d["available"]:
        assert "changes" in d and "summary" in d


# ---------------- Regression ----------------
def test_regression_patients_and_encounters(s, rahul_id, enc):
    r = s.get(f"{BASE_URL}/api/patients", headers=AUTH, timeout=30)
    assert r.status_code == 200 and len(r.json()) >= 3
    r = s.get(f"{BASE_URL}/api/patients/{rahul_id}", headers=AUTH, timeout=30)
    assert r.status_code == 200
    r = s.get(f"{BASE_URL}/api/encounters/{enc['id']}", headers=AUTH, timeout=30)
    assert r.status_code == 200 and r.json()["encounter"]["id"] == enc["id"]


def test_regression_documents_generate(s, rahul_id):
    e = s.post(
        f"{BASE_URL}/api/encounters",
        headers=JSON,
        json={"patient_id": rahul_id, "department": "General Medicine", "encounter_type": "OPD"},
        timeout=30,
    ).json()
    r = s.post(
        f"{BASE_URL}/api/documents/generate",
        headers=JSON,
        json={"encounter_id": e["id"], "doc_type": "chief_complaints"},
        timeout=120,
    )
    assert r.status_code == 200, r.text
    assert (r.json().get("content") or "").strip()


@pytest.mark.ai
def test_regression_medications_extract(s):
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (600, 200), "white")
    ImageDraw.Draw(im).text((20, 60), "Rx: TEST_Paracetamol 500mg 1 tab TDS x 5 days", fill="black")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    up = s.post(
        f"{BASE_URL}/api/upload", headers=AUTH, files={"file": ("TEST_rx.png", buf.getvalue(), "image/png")}, timeout=60
    )
    assert up.status_code == 200
    r = s.post(
        f"{BASE_URL}/api/medications/extract", headers=JSON, json={"attachment_id": up.json()["id"]}, timeout=120
    )
    assert r.status_code == 200, r.text
