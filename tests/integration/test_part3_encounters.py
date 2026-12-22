"""Part 3 automated tests — encounters + structured history + security hardening (live API, synthetic data).
Run: cd medios-api && python -m pytest tests/test_part3_encounters.py -q -n 0
Creates a synthetic patient + a second synthetic doctor, and removes everything it created afterwards.
"""

import concurrent.futures as cf
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), ".env"))
API = os.environ.get("EXPO_PUBLIC_BACKEND_URL", "http://localhost:8001") + "/api"
A_TOKEN = "medios-demo-session-token-2026"
B_TOKEN = f"synthetic-b-{uuid.uuid4().hex}"
B_UID = "user_synthetic_b_" + uuid.uuid4().hex[:6]
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TEST_PRES = "zz_test_presentation_" + uuid.uuid4().hex[:6]


def h(tok):
    return {"Authorization": f"Bearer {tok}"}


def call(method, path, tok=A_TOKEN, **kw):
    return requests.request(method, API + path, headers=h(tok), timeout=90, **kw)


@pytest.fixture(scope="module")
def ctx():
    mdb.users.insert_one(
        {
            "user_id": B_UID,
            "email": f"{B_UID}@synthetic.test",
            "name": "Synthetic B",
            "role": "Doctor",
            "onboarded": True,
        }
    )
    mdb.user_sessions.insert_one(
        {"session_token": B_TOKEN, "user_id": B_UID, "expires_at": datetime.now(timezone.utc) + timedelta(hours=1)}
    )
    mine = {"owner_id": "user_demodoctor01"}  # other suites may write their own doctors' data meanwhile
    before = {c: mdb[c].count_documents(mine) for c in ("patients", "encounters", "documents", "ecg_studies")}
    p = call(
        "POST", "/patients", json={"first_name": "Synthia", "last_name": "Testcase", "age": 52, "sex": "Female"}
    ).json()
    data = {"pid": p["id"], "before": before, "encs": []}
    yield data
    eids = data["encs"]
    for c in (
        "checklist_responses",
        "encounter_vitals",
        "encounter_findings",
        "encounter_history_entries",
        "history_summaries",
    ):
        mdb[c].delete_many({"encounter_id": {"$in": eids}})
    mdb.clinical_encounters.delete_many({"$or": [{"id": {"$in": eids}}, {"owner_id": B_UID}]})
    mdb.audit_events.delete_many(
        {"$or": [{"entity_id": {"$in": eids}}, {"detail.encounter_id": {"$in": eids}}, {"actor_id": B_UID}]}
    )
    resp_ids = []  # audit rows keyed by response ids were removed with actor filter below
    mdb.audit_events.delete_many(
        {
            "entity_type": {
                "$in": [
                    "checklist_responses",
                    "encounter_vitals",
                    "encounter_findings",
                    "encounter_history_entries",
                    "history_summaries",
                ]
            },
            "entity_id": {"$nin": resp_ids},
            "created_at": {"$gte": data.get("t0", "")},
            "actor_id": "user_demodoctor01",
        }
    )
    mdb.patients.delete_many({"id": p["id"]})
    mdb.audit_logs.delete_many({"patient_id": p["id"]})
    mdb.attachments.delete_many({"owner_id": B_UID})
    mdb.users.delete_one({"user_id": B_UID})
    mdb.user_sessions.delete_one({"session_token": B_TOKEN})
    for c in ("checklist_templates", "checklist_sections", "checklist_items", "checklist_options"):
        mdb[c].delete_many({"id": {"$regex": f"^gm_{TEST_PRES}"}})
    mdb.clinical_presentations.delete_many({"key": TEST_PRES})


def new_enc(ctx, complaints=None, tok=A_TOKEN, **extra):
    ctx.setdefault("t0", datetime.now(timezone.utc).isoformat())
    body = {
        "patient_id": ctx["pid"],
        "setting": "OPD",
        "complaints": complaints if complaints is not None else [{"presentation_key": "chest_pain"}],
        **extra,
    }
    r = call("POST", "/clinical/encounters", tok, json=body)
    assert r.status_code == 201, r.text
    ctx["encs"].append(r.json()["id"])
    return r.json()


def checklist(eid, tok=A_TOKEN):
    return call("GET", f"/clinical/encounters/{eid}/checklists", tok).json()["checklists"]


def items(eid):
    return {i["key"]: i for s in checklist(eid)[0]["template"]["sections"] for i in s["items"]}


def put(eid, iid, tok=A_TOKEN, **body):
    return call("PUT", f"/clinical/encounters/{eid}/responses/{iid}", tok, json=body)


def test_01_create_encounter_for_existing_patient(ctx):
    e = new_enc(ctx, encounter_at="2026-06-01T09:30:00+00:00", context="Synthetic test")
    assert e["status"] == "draft" and e["patient_id"] == ctx["pid"] and e["created_at"] and e["id"]
    assert e["complaints"][0]["presentation_key"] == "chest_pain"
    assert mdb.patients.count_documents({"id": ctx["pid"]}) == 1


def test_02_retrieve_authorised(ctx):
    eid = ctx["encs"][0]
    r = call("GET", f"/clinical/encounters/{eid}")
    assert r.status_code == 200 and r.json()["encounter"]["id"] == eid and r.json()["patient"]["id"] == ctx["pid"]
    lst = call("GET", f"/clinical/encounters?patient_id={ctx['pid']}&limit=5").json()
    assert lst["total"] >= 1 and lst["limit"] == 5


def test_03_cross_user_denied(ctx):
    eid = ctx["encs"][0]
    assert call("GET", f"/clinical/encounters/{eid}", B_TOKEN).status_code == 404
    assert call("GET", f"/clinical/encounters/{eid}/checklists", B_TOKEN).status_code == 404
    assert call("PATCH", f"/clinical/encounters/{eid}", B_TOKEN, json={"context": "x"}).status_code == 404
    iid = checklist(eid)[0]["template"]["sections"][0]["items"][0]["id"]
    assert put(eid, iid, B_TOKEN, state="negative").status_code == 404
    assert call("POST", f"/clinical/encounters/{eid}/reopen", B_TOKEN, json={"reason": "steal it"}).status_code == 404
    assert call("GET", "/clinical/encounters", B_TOKEN).json()["total"] == 0
    assert call("POST", "/clinical/encounters", B_TOKEN, json={"patient_id": ctx["pid"]}).status_code == 404
    assert requests.get(f"{API}/clinical/encounters/{eid}", timeout=30).status_code == 401


def test_04_chest_pain_loads_correct_checklist(ctx):
    tpl = checklist(ctx["encs"][0])[0]["template"]
    assert tpl["id"] == "gm_chest_pain.v2" and tpl["presentation"] == "chest_pain" and tpl["status"] == "approved"
    keys = {i["key"] for s in tpl["sections"] for i in s["items"]}
    assert {
        "onset",
        "duration",
        "site",
        "character",
        "radiation",
        "severity",
        "exertional",
        "sweating",
        "syncope",
        "cv_risk",
        "family_history",
    } <= keys


def test_04b_duration_structured(ctx):
    eid = ctx["encs"][0]
    iid = items(eid)["duration"]["id"]
    assert items(eid)["duration"]["response_type"] == "duration"
    assert put(eid, iid, state="positive", value="2 days").status_code == 422
    assert put(eid, iid, state="positive", value={"amount": 0, "unit": "days"}).status_code == 422
    assert put(eid, iid, state="positive", value={"amount": 3, "unit": "fortnights"}).status_code == 422
    r = put(eid, iid, state="positive", value={"amount": 2.5, "unit": "hours"})
    assert r.status_code == 200 and r.json()["value"] == {"amount": 2.5, "unit": "hours"}


def test_05_positive_and_negative(ctx):
    eid = ctx["encs"][0]
    it = items(eid)
    r = put(eid, it["character"]["id"], state="positive", value="Pressure / heaviness")
    assert r.status_code == 200 and r.json()["revision"] == 1
    for k in ("template_version", "entered_by", "source", "created_at", "encounter_id", "item_id"):
        assert r.json()[k] is not None
    assert put(eid, it["sweating"]["id"], state="negative").json()["state"] == "negative"
    assert put(eid, it["severity"]["id"], state="positive", value=7).status_code == 200


def test_06_07_unknown_and_not_assessed_not_negative(ctx):
    eid = ctx["encs"][0]
    it = items(eid)
    assert put(eid, it["syncope"]["id"], state="unknown").json()["state"] == "unknown"
    assert put(eid, it["palpitations"]["id"], state="not_assessed").json()["state"] == "not_assessed"
    cl = checklist(eid)[0]
    assert it["radiation"]["id"] not in cl["responses"]
    c = call("POST", f"/clinical/encounters/{eid}/history-summary", json={"use_ai": False}).json()["structured"][
        "complaints"
    ][0]
    assert {n["question"] for n in c["relevant_negatives"]} == {"Sweating"}
    assert {"Syncope / pre-syncope", "Palpitations"} <= {u["question"] for u in c["unknown_or_unassessed"]}
    assert "Radiation" in {m["question"] for m in c["no_response"]}


def test_08_incomplete_save_and_resume(ctx):
    eid = ctx["encs"][0]
    g = call("GET", f"/clinical/encounters/{eid}").json()
    prog = g["checklists"][0]["progress"]
    assert 0 < prog["answered"] < prog["total"] and prog["required_answered"] < prog["required_total"]
    assert g["encounter"]["status"] == "in_progress"
    assert len(checklist(eid)[0]["responses"]) == prog["answered"]


def test_09_change_response_keeps_history_and_audit(ctx):
    eid = ctx["encs"][0]
    iid = items(eid)["syncope"]["id"]
    r = put(eid, iid, state="positive", notes="one episode", expected_revision=1)
    assert r.status_code == 200 and r.json()["revision"] == 2 and r.json()["supersedes"]
    hist = call("GET", f"/clinical/encounters/{eid}/responses/{iid}/history").json()["revisions"]
    assert [x["state"] for x in hist] == ["positive", "unknown"]
    assert mdb.audit_events.find_one(
        {
            "action": "checklist_response_changed",
            "detail.item_id": iid,
            "detail.from_state": "unknown",
            "detail.to_state": "positive",
        }
    )
    assert put(eid, iid, state="negative", expected_revision=1).status_code == 409


def test_10_old_template_version_stays_pinned(ctx):
    from app.clinical import gm_templates

    v1 = {"title": "Test v1", "sections": [("S", [gm_templates._i("q1", "Question one", required=True)])]}
    v2 = {
        "title": "Test v2",
        "sections": [("S", [gm_templates._i("q1", "Question one (reworded)"), gm_templates._i("q2", "New question")])],
    }
    mdb.clinical_presentations.insert_one(
        {
            "id": TEST_PRES,
            "key": TEST_PRES,
            "name": "Test presentation",
            "specialty": "general_medicine",
            "active": True,
        }
    )

    def seed(version, tpl):
        t, s, i, _o = gm_templates.build_documents(TEST_PRES, version, tpl)
        mdb.checklist_templates.insert_one(t)
        mdb.checklist_sections.insert_many(s)
        mdb.checklist_items.insert_many(i)

    seed(1, v1)
    old = new_enc(ctx, [{"presentation_key": TEST_PRES}])
    seed(2, v2)
    newer = new_enc(ctx, [{"presentation_key": TEST_PRES}])
    assert old["complaints"][0]["template_version"] == 1 and newer["complaints"][0]["template_version"] == 2
    old_tpl = checklist(old["id"])[0]["template"]
    assert old_tpl["version"] == 1 and [i["text"] for i in old_tpl["sections"][0]["items"]] == ["Question one"]
    assert put(old["id"], f"gm_{TEST_PRES}.v2.q2", state="positive").status_code == 422


def test_11_vitals_with_units_and_timestamps(ctx):
    r = call(
        "POST",
        f"/clinical/encounters/{ctx['encs'][0]}/vitals",
        json={
            "vitals": [
                {"name": "bp", "value": 142, "value_2": 88, "unit": "mmHg", "captured_at": "2026-06-01T09:40:00+00:00"},
                {"name": "temp", "value": 100.4, "unit": "°F"},
                {"name": "spo2", "value": 96, "unit": "%", "source": "device"},
                {"name": "glucose", "value": 7.8, "unit": "mmol/L"},
            ]
        },
    )
    assert r.status_code == 201, r.text
    saved = r.json()["saved"]
    temp = next(v for v in saved if v["name"] == "temp")
    assert temp["value"] == 100.4 and temp["unit"] == "°F"
    assert all(v["captured_at"] and v["entered_by"] and v["source"] for v in saved)


@pytest.mark.parametrize(
    "vital",
    [
        {"name": "hr", "value": 900, "unit": "bpm"},
        {"name": "spo2", "value": 120, "unit": "%"},
        {"name": "temp", "value": 37, "unit": "K"},
        {"name": "bp", "value": 80, "value_2": 120, "unit": "mmHg"},
        {"name": "bp", "value": 120, "unit": "mmHg"},
        {"name": "gcs", "value": 12.5, "unit": "score"},
        {"name": "hr", "value": "fast", "unit": "bpm"},
        {"name": "pulse_pressure", "value": 40, "unit": "mmHg"},
        {"name": "hr", "value": 80, "unit": "bpm", "extra_field": 1},
    ],
)
def test_12_reject_invalid_measurements(ctx, vital):
    assert call("POST", f"/clinical/encounters/{ctx['encs'][0]}/vitals", json={"vitals": [vital]}).status_code == 422


def test_12b_reject_malformed_input(ctx):
    eid = ctx["encs"][0]
    it = items(eid)
    assert put(eid, it["sweating"]["id"], state="maybe").status_code == 422
    assert put(eid, it["severity"]["id"], state="positive", value=14).status_code == 422
    assert put(eid, it["character"]["id"], state="positive", value="Made-up option").status_code == 422
    assert put(eid, it["sweating"]["id"], state="negative", value="text").status_code == 422
    assert call("POST", "/clinical/encounters", json={"complaints": [{}]}).status_code == 422
    assert call("POST", "/clinical/encounters", json={"setting": "Moon"}).status_code == 422
    big = requests.post(
        API + "/clinical/encounters",
        data="x" * 300000,
        timeout=60,
        headers={**h(A_TOKEN), "Content-Type": "application/json"},
    )
    assert big.status_code == 413
    hr = call(
        "POST", f"/clinical/encounters/{eid}/vitals", json={"vitals": [{"name": "hr", "value": 900, "unit": "bpm"}]}
    )
    assert hr.json()["detail"].startswith("Heart rate: 900 bpm")


def test_13_summary_is_source_supported(ctx):
    eid = ctx["encs"][0]
    call(
        "POST",
        f"/clinical/encounters/{eid}/additional-history",
        json={"domain": "allergies", "state": "positive", "text": "Penicillin — rash"},
    )
    call("POST", f"/clinical/encounters/{eid}/additional-history", json={"domain": "pregnancy", "state": "unknown"})
    call("POST", f"/clinical/encounters/{eid}/findings", json={"system": "cardiovascular", "text": "S1 S2 heard"})
    s = call("POST", f"/clinical/encounters/{eid}/history-summary", json={"use_ai": True})
    assert s.status_code == 201, s.text
    s = s.json()
    st, c = s["structured"], s["structured"]["complaints"][0]
    responses = checklist(eid)[0]["responses"]
    assert {p["item_id"] for p in c["relevant_positives"]} == {
        k for k, v in responses.items() if v["state"] == "positive"
    }
    assert {n["item_id"] for n in c["relevant_negatives"]} == {
        k for k, v in responses.items() if v["state"] == "negative"
    }
    assert st["allergy_history"][0]["text"] == "Penicillin — rash" and st["pregnancy"][0]["state"] == "unknown"
    assert {v["name"] for v in st["vitals_latest"]} == {"bp", "temp", "spo2", "glucose"} and "hr" in st[
        "vitals_not_recorded"
    ]
    assert sorted(s["source_response_ids"]) == sorted(v["id"] for v in responses.values())
    if s["ai_generated"]:
        assert s["ai_label"].startswith("AI-generated")
        low = s["hpi_ai_text"].lower()
        assert not any(w in low for w in ("no radiation", "non-radiating", "denies radiation"))
    e = call(
        "POST",
        f"/clinical/encounters/{eid}/history-summary/edit",
        json={"clinician_text": "Edited by clinician.", "expected_version": s["version"]},
    ).json()
    assert e["version"] == s["version"] + 1 and e["kind"] == "clinician_edited"
    assert e["hpi_ai_text"] == s["hpi_ai_text"] and e["structured"] == st
    same = call(
        "POST", f"/clinical/encounters/{eid}/history-summary/edit", json={"clinician_text": "Edited by clinician."}
    ).json()
    assert same.get("unchanged") and same["version"] == e["version"]


def test_14_existing_features_still_work(ctx):
    for p in ("/auth/me", "/patients", f"/patients/{ctx['pid']}", "/dashboard", "/documents", "/complaints"):
        assert call("GET", p).status_code == 200, p
    assert call("GET", "/usage").json()["unlimited"] is True
    legacy = call("POST", "/encounters", json={"patient_id": ctx["pid"]})
    assert legacy.status_code == 200
    mdb.encounters.delete_one({"id": legacy.json()["id"]})
    mine = {"owner_id": "user_demodoctor01"}
    after = {c: mdb[c].count_documents(mine) for c in ("encounters", "documents", "ecg_studies")}
    assert after == {k: ctx["before"][k] for k in after}


def test_15_concurrent_and_repeated_saves(ctx):
    eid = ctx["encs"][0]
    iid = items(eid)["onset"]["id"]
    with cf.ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda _: put(eid, iid, state="positive", value="Sudden"), range(8)))
    assert all(r.status_code == 200 for r in res), [r.text for r in res]
    assert len(call("GET", f"/clinical/encounters/{eid}/responses/{iid}/history").json()["revisions"]) == 1
    key = uuid.uuid4().hex
    body = {"patient_id": ctx["pid"], "complaints": [{"presentation_key": "fever"}], "client_request_id": key}
    with cf.ThreadPoolExecutor(5) as ex:
        out = list(ex.map(lambda _: call("POST", "/clinical/encounters", json=body), range(5)))
    ids = {o.json()["id"] for o in out}
    ctx["encs"].extend(ids)
    assert len(ids) == 1 and mdb.clinical_encounters.count_documents({"client_request_id": key}) == 1


def test_16_lifecycle_and_reopen(ctx):
    eid = ctx["encs"][0]
    assert call("PATCH", f"/clinical/encounters/{eid}", json={"status": "completed"}).status_code == 422
    plan = {"no_medicines": True, "general_instructions": []}  # completing needs a settled prescription (ADR-029)
    assert call("PUT", f"/clinical/encounters/{eid}/prescription/plan", json=plan).status_code == 200
    assert call("PATCH", f"/clinical/encounters/{eid}", json={"status": "completed"}).status_code == 200
    assert put(eid, items(eid)["sweating"]["id"], state="unknown").status_code == 409
    assert call("PATCH", f"/clinical/encounters/{eid}", json={"status": "in_progress"}).status_code == 409
    assert call("POST", f"/clinical/encounters/{eid}/reopen", json={"reason": "x"}).status_code == 422
    r = call("POST", f"/clinical/encounters/{eid}/reopen", json={"reason": "Late history from family"})
    assert r.status_code == 200 and r.json()["status"] == "in_progress"
    assert mdb.audit_events.find_one({"action": "encounter_reopened", "entity_id": eid})


# ---------- Security hardening ----------
def test_17_file_download_owner_only(ctx):
    aid = str(uuid.uuid4())
    mdb.attachments.insert_one(
        {
            "id": aid,
            "owner_id": B_UID,
            "patient_id": None,
            "encounter_id": None,
            "storage_path": "medios/none",
            "deleted_at": None,
        }
    )
    assert call("GET", f"/files/{aid}").status_code == 404
    assert requests.get(f"{API}/files/{aid}", timeout=30).status_code == 401
    mdb.attachments.update_one(
        {"id": aid}, {"$set": {"owner_id": "user_demodoctor01", "patient_id": "someone-elses-patient"}}
    )
    assert call("GET", f"/files/{aid}").status_code == 404
    mdb.attachments.update_one({"id": aid}, {"$set": {"patient_id": None, "deleted_at": "2026-01-01"}})
    assert call("GET", f"/files/{aid}").status_code == 404
    mdb.attachments.delete_one({"id": aid})


def test_18_cors_restricted():
    bad = requests.options(
        f"{API}/patients",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
        timeout=30,
    )
    assert "access-control-allow-origin" not in {k.lower() for k in bad.headers}
    ok = requests.options(
        f"{API}/patients",
        headers={
            "Origin": "http://localhost:8081",  # allowed by the default regex (localhost only)
            "Access-Control-Request-Method": "GET",
        },
        timeout=30,
    )
    assert ok.headers.get("access-control-allow-origin")


def test_19_admin_email_from_config_only():
    app_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "app")
    src = ""
    for folder, _dirs, names in os.walk(app_dir):
        for n in names:
            if n.endswith(".py"):
                src += open(os.path.join(folder, n), encoding="utf-8").read()
    assert "@gmail.com" not in src
    assert os.environ.get("ADMIN_EMAILS")
    assert call("GET", "/admin/overview").status_code == 403  # demo doctor is not admin
