"""What an ECG text says is there. Missing ST elevation is the worst mistake; the next worst is an alarm on every normal
ECG, because doctors learn to ignore it. Synthetic wording only."""

import asyncio
import copy
import os
from types import SimpleNamespace

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27018")
os.environ.setdefault("DB_NAME", "medios_test_unit")

import pytest  # noqa: E402

from app.api.routers import documents  # noqa: E402
from app.api.routers.ecg import _tidy  # noqa: E402
from app.data import cardio_data  # noqa: E402
from app.schemas.request_bodies import GenerateBody  # noqa: E402
from app.services.ecg_leads import leads_in  # noqa: E402
from app.services.ecg_text import says_nothing  # noqa: E402

pytestmark = pytest.mark.unit

NORMAL = {
    "rhythm": "Normal sinus rhythm",
    "quality": {"grade": "GOOD", "issues": []},
    "st_segments": "Isoelectric in all leads",
    "t_waves": "Normal",
    "conduction": "Normal",
    "rapid_read": "Normal sinus rhythm at 72 bpm.",
    "urgent_flags": [],
    "other_findings": [],
    "ischemia": {
        "assessable": True,
        "st_elevation_leads": [],
        "st_depression_leads": [],
        "t_inversion_leads": [],
        "territory": "None identified",
        "summary": "",
    },
}


def reading(ischemia: dict | None = None, **fields) -> dict:
    out = copy.deepcopy({**NORMAL, **fields})
    out["ischemia"].update(ischemia or {})
    return out


def merged(*passes: dict) -> tuple[dict, dict]:
    result, meta = cardio_data.merge_ecg_passes([_tidy(copy.deepcopy(p)) for p in passes])
    return cardio_data.enforce_ischemia_safety(result), meta


@pytest.mark.parametrize("field", ["summary", "st_segments", "rapid_read"])
@pytest.mark.parametrize(
    "text",
    [
        "No ST elevation, ST depression, or T-wave inversion identified.",
        "No significant ST elevation, ST depression or T-wave inversion to suggest ischemia.",
        "No ST elevation or ST depression.",
        "No acute ST-T changes to suggest ischemia.",
        "No evidence of acute or significant ST elevation.",
        "There is no definite evidence of ischemic ST elevation or depression.",
        "No features to suggest acute STEMI.",
        "STEMI criteria not met.",
        "ST elevation is not seen in any lead.",
        "ST elevation: none. ST depression: none. T-wave inversion: none.",
        "ST elevation: none, ST depression: none, T-wave inversion: none",
        "No pathological ST elevation, ST depression or abnormal T-wave inversion.",
        "Normal T-wave inversion in aVR and V1 only; ST segments isoelectric.",
        "T wave inversion in aVR and V1 is a normal finding.",
        "ST segments isoelectric in all leads; no ST elevation, ST depression or T wave inversion.",
        "ST segments isoelectric throughout. No ischemic changes.",
        "No convincing ST-segment elevation/depression.",
        "Neither ST elevation nor ST depression is present.",
        "No ST elevation in II, III, aVF, or ST depression in V1-V3.",
        "No ST elevation in V1-V6 and no ST depression in the lateral leads.",
        "Sinus rhythm without ST elevation, ST depression or T wave inversion.",
        "ST elevation absent. Nonischemic tracing.",
        "The tracing doesn't show ST elevation.",
        "ST segments not assessable",
        "No ST elevation but occasional pauses noted.",
        "No elevation of the ST segments, no depressed ST segments.",
    ],
)
def test_a_normal_text_raises_no_alarm(field, text):
    ecg = reading({"summary": text}) if field == "summary" else reading(**{field: text})
    result, meta = merged(ecg, ecg, ecg)
    assert result["urgent_flags"] == [] and not meta["disagreement"]


@pytest.mark.parametrize("field", ["summary", "st_segments", "rapid_read"])
@pytest.mark.parametrize(
    "text",
    [
        "ST elevation in V2-V4.",
        "3 mm ST-segment elevation V2-V4",
        "No ST elevation in the limb leads but marked ST elevation in V2 to V4",
        "No ST elevation in the inferior leads, ST elevation of 3 mm in V2-V4",
        "No ST elevation except in V2-V4",
        "No ST elevation apart from V2-V4 (3 mm)",
        "No ectopy, ST elevation in V2-V4",
        "No ectopy, marked ST elevation anteriorly",
        "No ectopy or pauses, ST elevation present",
        "Normal sinus rhythm with ST elevation in V2-V4",
        "Normal sinus rhythm, no arrhythmia, ST elevation in V2-V4, STEMI or pericarditis",
        "ST elevation in V2-V4: no reciprocal changes",
        "ST elevation in V2-V4, not seen on the limb leads",
        "ST elevation V2-V4; STEMI criteria met",
        "ST elevation is not normal here",
        "STEMI cannot be excluded",
        "Cannot exclude acute STEMI",
        "Not only ST elevation but also hyperacute T waves in V2-V4",
        "Tombstone pattern in V1-V4",
        "No P waves. ST elevation in II, III, aVF",
        "No T wave inversion but ST elevation in II, III and aVF",
        "Acute anterior STEMI pattern",
        "Elevated ST segments in V2-V4",
        "Elevation of the ST segment in the anterior leads",
    ],
)
def test_st_elevation_in_words_is_never_lost(field, text):
    ecg = reading({"summary": text}) if field == "summary" else reading(**{field: text})
    for passes in ([ecg] * 3, [reading(), ecg, reading()], [reading(), reading(), ecg]):
        result, meta = merged(*passes)
        assert "ST elevation" in result["urgent_flags"][0]
        assert meta["disagreement"] is (len({id(p) for p in passes}) > 1)


@pytest.mark.parametrize(
    "text",
    [
        "ST depression in V4-V6",
        "No ST elevation, ST depression in V4-V6",
        "No ST elevation. T wave inversion V1-V4.",
        "No ST elevation and T wave inversion in V1-V4",
        "No ST elevation but ST depression in V4-V6",
        "Hyperacute T waves in V2-V3",
    ],
)
def test_other_ischemic_changes_in_words_are_flagged_as_what_they_are(text):
    result, _ = merged(*[reading(st_segments=text)] * 3)
    assert len(result["urgent_flags"]) == 1 and "may reflect ischemia" in result["urgent_flags"][0]


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (["II", "III", "aVF"], ["II", "III", "aVF"]),
        ("V1-V4", ["V1", "V2", "V3", "V4"]),
        ("V1-4", ["V1", "V2", "V3", "V4"]),
        ("L2, L3, aVF", ["II", "III", "aVF"]),
        ("None in the limb leads, V1-V4 3 mm", ["V1", "V2", "V3", "V4"]),
        ("No elevation in the inferior leads, V2-V4 3 mm", ["V2", "V3", "V4"]),
        ("None in limb leads, 2 mm in V1-V4", ["V1", "V2", "V3", "V4"]),
        ("Not in II, III, aVF - present in V2-V4", ["V2", "V3", "V4"]),
        ("None apart from V2-V4", ["V2", "V3", "V4"]),
        ("None other than V2-V4 (3 mm)", ["V2", "V3", "V4"]),
        ("Absent in limb leads, present in V1-V4", ["V1", "V2", "V3", "V4"]),
        ("No reciprocal change. V2-V4 3 mm", ["V2", "V3", "V4"]),
        ("no Q waves yet, V2-V4 elevated 3 mm", ["V2", "V3", "V4"]),
        ("V2-V4 (no reciprocal changes)", ["V2", "V3", "V4"]),
        ("V2-V4 (normal in the limb leads)", ["V2", "V3", "V4"]),
        ("V1-V3 2.5 mm, rest isoelectric", ["V1", "V2", "V3"]),
        ("V2-V4 3 mm, no reciprocal depression in II, III, aVF", ["V2", "V3", "V4"]),
        ([{"lead": "V2", "mm": 3}, {"lead": "V1", "mm": 0}], ["V2"]),
        ({"II": False, "V2": True}, ["V2"]),
        ({"II": 0, "V2": 2, "V3": "3 mm"}, ["V2", "V3"]),
        ({"leads": ["V2", "V3"]}, ["V2", "V3"]),
        ({"anterior": ["V2", "V3"]}, ["V2", "V3"]),
        # No lead is named: the words stay, so that the flag is raised.
        ("inferior leads", ["inferior leads"]),
        ("anterior leads, unable to read the exact labels", ["anterior leads, unable to read the exact labels"]),
        (["anterior leads (labels unclear)"], ["anterior leads (labels unclear)"]),
        (["anterior chest leads, exact labels cannot be confirmed"],) * 2,
        (["inferior leads - early repolarisation or normal variant possible"],) * 2,
        ("diffuse", ["diffuse"]),
        (True, ["leads not named"]),
        ({"anterior": True}, ["anterior"]),
        # Nothing there.
        *[
            (nothing, [])
            for nothing in (
                None,
                False,
                [],
                "",
                "none",
                "None identified",
                "N/A",
                ["none"],
                "Not assessable",
                "Unable to assess",
                "unknown",
                "Normal",
                "No elevation in II, III, aVF",
                "No significant elevation > 1 mm in any lead",
                "Isoelectric in I, II, III, aVF, V1-V6",
                "Normal in all leads I, II, III, aVR, aVL, aVF, V1-V6",
                [{"lead": x, "mm": 0} for x in ("I", "II", "V1")],
                ["I: isoelectric", "II: isoelectric", "V1: 0 mm"],
                {"I": 0, "II": 0, "V2": 0},
                {"I": "isoelectric", "V2": None},
            )
        ],
    ],
)
def test_leads_in_whatever_the_model_wrote(given, expected):
    assert leads_in(copy.deepcopy(given)) == expected


@pytest.mark.parametrize(
    ("flag", "nothing"),
    [
        ("None identified", True),
        ("No urgent findings", True),
        ("No ST elevation or other life-threatening pattern seen", True),
        ("Nothing urgent", True),
        ("No acute ischemic changes, no arrhythmia", True),
        ("n/a", True),
        ("ST elevation in V2-V4", False),
        ("No P waves: possible atrial fibrillation", False),
        ("No P waves", False),
        ("No capture after pacing spikes", False),
        ("No ST elevation, ventricular tachycardia at 180 bpm", False),
        ("No ST elevation in the limb leads but 3 mm in V2-V4", False),
        ("Not sinus rhythm", False),
    ],
)
def test_a_flag_that_says_nothing_is_urgent(flag, nothing):
    assert says_nothing(flag) is nothing


STE = reading(
    {"st_elevation_leads": ["V2", "V3", "V4"], "territory": "Anterior", "summary": "ST elevation V2-V4"},
    st_segments="ST elevation V2-V4",
)


@pytest.mark.parametrize("order", [0, 1, 2])
def test_a_flag_that_says_no_does_not_hide_st_elevation(order):
    passes = [STE, STE]
    passes.insert(order, reading(urgent_flags=["No ST elevation or other life-threatening pattern seen"]))
    result, meta = merged(*passes)
    assert len(result["urgent_flags"]) == 1 and result["urgent_flags"][0].startswith("ST elevation in V2, V3, V4")
    assert meta["disagreement"]


def test_flags_that_say_nothing_are_not_flags():
    result, meta = merged(
        reading(urgent_flags=["None identified"]), reading(urgent_flags=["No urgent findings"]), reading()
    )
    assert result["urgent_flags"] == [] and not meta["disagreement"]


def test_an_old_scar_in_the_flags_does_not_hide_new_st_depression():
    scar = reading(urgent_flags=["Q waves in III: old ischemic scar possible"])
    new = reading({"st_depression_leads": ["V4", "V5", "V6"]})
    result, _ = merged(scar, new, new)
    assert any(f.startswith("ST depression in V4, V5, V6") for f in result["urgent_flags"])


def test_the_territory_belongs_to_the_leads_in_the_flag():
    lateral = reading({"st_depression_leads": ["aVL"], "territory": "Lateral"})
    inferior = reading({"st_elevation_leads": ["II", "III", "aVF"], "territory": "Inferior"})
    result, _ = merged(lateral, inferior, inferior)
    assert result["urgent_flags"][0].startswith("ST elevation in II, III, aVF (Inferior)")
    assert result["ischemia"]["territory"] == "Inferior"


BLURRED = reading(
    {"assessable": False, "summary": "ST segments not assessable"},
    quality={"grade": "NON_DIAGNOSTIC", "issues": ["blurred"]},
    st_segments="not assessable",
    limitations=["Chest leads out of focus"],
)


def test_an_unreadable_tracing_is_not_called_normal_because_one_reading_was_sure():
    result, meta = merged(reading({"summary": "ST segments isoelectric"}), BLURRED, BLURRED)
    assert result["ischemia"]["assessable"] is False
    assert result["quality"] == {"grade": "NON_DIAGNOSTIC", "issues": ["blurred"]}
    assert result["limitations"] == ["Chest leads out of focus"]
    assert meta["disagreement"] and "2 of 3 passes could not assess" in meta["note"]


def test_one_unsure_reading_is_mentioned():
    result, meta = merged(reading(), reading(), BLURRED)
    assert result["ischemia"]["assessable"] is True and result["quality"]["grade"] == "NON_DIAGNOSTIC"
    assert meta["disagreement"] and "1 of 3 passes could not assess" in meta["note"]


def test_st_elevation_seen_on_a_poor_tracing_is_still_flagged():
    result, _ = merged(BLURRED, BLURRED, STE)
    assert result["urgent_flags"][0].startswith("ST elevation in V2, V3, V4") and result["ischemia"]["assessable"]


def test_conduction_and_other_findings_of_every_reading_are_kept():
    block = reading(conduction="Complete heart block", other_findings=["Brugada type 1 pattern V1-V2"])
    result, meta = merged(reading(), block, block)
    assert "Complete heart block" in result["conduction"]
    assert result["other_findings"] == ["Brugada type 1 pattern V1-V2"]
    assert meta["disagreement"] and "conduction" in meta["note"]


def test_the_same_conduction_in_other_words_is_no_disagreement():
    _, meta = merged(
        reading(conduction="Normal"), reading(conduction="No AV block, no bundle branch block"), reading(conduction="")
    )
    assert not meta["disagreement"]


def test_a_no_in_one_field_does_not_hide_the_next_from_the_suggested_history():
    asks = cardio_data.suggested_history_from_ecg(
        {"rhythm": "Sinus rhythm", "st_segments": "No ST elevation", "t_waves": "T wave inversion in V1-V4"}
    )
    assert [a["finding"] for a in asks] == ["Ischemic / prior-MI pattern"]
    normal = reading({"summary": "No ST elevation, ST depression, or T-wave inversion identified."})
    assert cardio_data.suggested_history_from_ecg(normal) == []


@pytest.mark.parametrize(("status", "sent"), [("CLINICIAN_CONFIRMED", True), ("CLINICIAN_EDITED", False)])
def test_the_older_heart_document_calls_an_ai_reading_approved_only_when_it_was(monkeypatch, status, sent):
    """A doctor who emptied the note did not approve the AI text."""
    prompts = []

    def found(row: dict) -> SimpleNamespace:
        async def find_one(*args, **kwargs):
            return row

        return SimpleNamespace(find_one=find_one)

    async def nothing(*args, **kwargs):
        return None

    async def model(system: str, prompt: str) -> str:
        prompts.append(prompt)
        raise InterruptedError  # nothing after the call matters here

    ecg = {"review_status": status, "clinician_interpretation": "", "ai_interpretation": {"rapid_read": "AF"}}
    encounter = {"id": "e", "patient_id": "p", "cardio": {"presentation": "chest_pain", "answers": {}}}
    db = SimpleNamespace(encounters=found(encounter), patients=found({"id": "p"}), ecg_studies=found(ecg))
    for name, stand_in in {"db": db, "ensure_unlocked": nothing, "ai_generate": model}.items():
        monkeypatch.setattr(documents, name, stand_in)
    monkeypatch.setattr(documents, "check_and_increment_usage", nothing)
    monkeypatch.setattr(documents, "burst_ok", lambda *args, **kwargs: True)
    body = GenerateBody(encounter_id="e", doc_type="cardiovascular_history")
    with pytest.raises(InterruptedError):
        asyncio.run(documents.generate_document(body, {"user_id": "u"}))
    assert ("APPROVED ECG INTERPRETATION" in prompts[0]) is sent
