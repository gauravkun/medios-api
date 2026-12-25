"""ECG wording, third set: a rule that keeps a denied finding quiet must not silence a stated one. Synthetic wording only."""

import copy
import os
import time

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27018")
os.environ.setdefault("DB_NAME", "medios_test_unit")

import pytest  # noqa: E402

from app.api.routers.ecg import _tidy  # noqa: E402
from app.data import cardio_data  # noqa: E402
from app.services.ecg_leads import leads_in  # noqa: E402

pytestmark = pytest.mark.unit

NORMAL = {
    "rhythm": "Normal sinus rhythm",
    "st_segments": "Isoelectric in all leads",
    "t_waves": "Normal",
    "conduction": "Normal",
    "p_waves": "Normal",
    "q_waves": "None",
    "hypertrophy": "None",
    "rapid_read": "Normal sinus rhythm at 72 bpm.",
    "ischemia": {"assessable": True, "st_elevation_leads": [], "st_depression_leads": [], "t_inversion_leads": []},
}
V2_V4 = ["V2", "V3", "V4"]
INFERIOR = ["II", "III", "aVF"]
STE, STD, TWI = "st_elevation_leads", "st_depression_leads", "t_inversion_leads"


def reading(field: str = "rapid_read", value: object = "Normal sinus rhythm at 72 bpm.") -> dict:
    ecg = copy.deepcopy(NORMAL)
    (ecg["ischemia"] if field in ("summary", STE, STD, TWI) else ecg)[field] = value
    return ecg


def merged(*passes: dict) -> tuple[dict, dict]:
    result, meta = cardio_data.merge_ecg_passes([_tidy(copy.deepcopy(p)) for p in passes])
    return cardio_data.enforce_ischemia_safety(result), meta


def flags(field: str, value: object) -> list[str]:
    return merged(*[reading(field, value)] * 3)[0]["urgent_flags"]


@pytest.mark.parametrize("field", ["summary", "st_segments", "rapid_read"])
@pytest.mark.parametrize(
    "text",
    [
        "Normal ST segments and T wave inversion in V2-V4.",
        "Normal ST segments and T waves inverted in V1-V4.",
        "Normal ST segment and T-wave inversion in II, III, aVF.",
        "Sinus rhythm, normal ST segments and T wave inversion in V4-V6.",
        "No abnormal ST segments and T wave inversion in V2-V4.",
        "T waves inverted throughout except V1.",
        "T waves inverted everywhere except aVR.",
        "T wave inversion not only in V1.",
        "T wave inversion not limited to V1.",
        "T waves inverted, aVR upright.",
        "RSR' in V1 and T wave inversion.",
        "Tall R in V1, T wave inversion.",
        "Dominant R wave in V1 with T wave inversion.",
        "T wave inversion in leads 2, 3 and aVR.",
        "Artefact in V1 but T wave inversion elsewhere.",
        "No ST depression, ST elevation present, T wave inversion present.",
        "No ischemia, ST elevation seen, T wave inversion seen.",
        "No ST depression, acute STEMI, hyperacute T waves.",
        "No ST depression, significant ST elevation, T wave inversion.",
        "No T wave inversion, definite ST elevation and hyperacute T waves.",
        "Yesterday ST elevation in V2-V4 was absent, today it is 3 mm.",
        "On the prior tracing ST elevation in V2-V4 was not seen, now clearly visible.",
        "ST elevation in V2-V4 was not present, so this is new.",
        "On the previous ECG ST elevation in V2-V4 was not present.",
        "ST elevation in V2-V4 was absent, now 3 mm.",
        "ST elevation is no longer seen in V5-V6 and persists in V2-V4.",
        "ST elevation is no longer seen in V5-V6 and remains in V2-V4.",
        "ST elevation no longer present in V5-V6 and now confined to V2-V4.",
        "ST elevation now absent in V5 and still 2 mm in V2.",
        "ST elevation is now absent in V5-V6, still in V2-V4.",
        "Inferior ST elevation is no longer seen in V6.",
        "Widespread ST depression 0 mm in V6.",
        "Anterolateral ST elevation and pauses are absent.",
        "Acute anterior STEMI and pathological Q waves are absent.",
        "Severe ST elevation and pauses are not seen.",
        "None of these changes explain ST elevation in V2-V4.",
        "Nothing to suggest a benign cause of ST elevation in V2-V4.",
        "Lack of a benign explanation for ST elevation in V2-V4.",
        "None of the inferior leads spared by ST elevation.",
    ],
)
def test_a_stated_change_is_not_silenced(field, text):
    assert flags(field, text)


@pytest.mark.parametrize("field", ["summary", "st_segments", "rapid_read"])
@pytest.mark.parametrize(
    "text",
    [
        "Inverted P-waves in II, III, aVF, junctional rhythm.",
        "P-waves inverted in II, III, aVF.",
        "U-waves inverted in V5.",
        "Elevated precordial voltages consistent with LVH.",
        "Elevated lateral voltages, LVH.",
        "Elevated V2-V4 voltages.",
        "Elevated R-wave voltage in V5-V6.",
        "Elevated limb lead noise.",
        "No ST elevation and depression.",
        "No significant ST elevation and depression in any lead.",
        "No ST elevation, ST depression, T wave inversion seen.",
        "T wave inversion in aVR and V1 only.",
        "ST elevation is no longer seen.",
        "ST elevation 0 mm in all leads.",
        "Upright throughout, except aVR where it is normally inverted.",
        "No abnormal T wave inversion (aVR inverted, normal).",
        "Old inferior infarct.",
        "No NSTEMI.",
        "aVR: ST isoelectric, T wave inverted",
        "V1: rS, ST isoelectric, T inverted",
    ],
)
def test_what_is_no_st_or_t_change_stays_quiet(field, text):
    assert flags(field, text) == []


@pytest.mark.parametrize("field", ["summary", "rapid_read", "observations"])
@pytest.mark.parametrize(
    "text",
    ["Changes suggest NSTEMI", "Evolving anterior myocardial infarction", "Acute on old inferior infarction"],
)
def test_an_infarction_that_is_going_on_is_flagged(field, text):
    assert flags(field, [text] if field == "observations" else text)


def test_reciprocal_changes_are_read_too():
    assert flags("reciprocal_changes", "ST depression in I and aVL")
    assert flags("reciprocal_changes", "None") == flags("reciprocal_changes", "No reciprocal ST depression") == []


@pytest.mark.parametrize(
    "text",
    [
        "Widespread ST elevation",
        "ST elevation in all leads",
        "ST elevation in I and aVL",
        "Septal ST elevation",
        "ST elevation of 0.3 mV",
    ],
)
def test_st_elevation_with_a_place_counts_on_an_unreadable_tracing(text):
    ecg = {**reading(), "st_segments": text, "ischemia": {"assessable": False, "st_elevation_leads": []}}
    assert merged(ecg, ecg, ecg)[0]["urgent_flags"][0].startswith("ST elevation")


def test_a_change_only_one_reading_describes_is_flagged_after_the_merge():
    result, meta = merged(reading(), reading(), reading("st_segments", "ST elevation in V2-V4"))
    assert result["st_segments"] == "Isoelectric in all leads / ST elevation in V2-V4"
    assert result["urgent_flags"][0].startswith("ST elevation") and meta["disagreement"] is True


@pytest.mark.parametrize("text", ["None inverted.", "None inverted, all upright.", "All upright, none inverted."])
def test_none_inverted_is_a_denial(text):
    assert flags("t_waves", text) == []


def test_a_normal_tracing_read_lead_by_lead_stays_quiet():
    leads = ["I", "II", "III", "aVR", "aVL", "aVF", "V1", "V2", "V3", "V4", "V5", "V6"]
    steps = [f"{lead}: ST isoelectric, T {'inverted' if lead in ('aVR', 'V1') else 'upright'}" for lead in leads]
    result, meta = merged(reading(), reading(), reading("observations", steps))
    assert result["urgent_flags"] == [] and meta["disagreement"] is False
    assert cardio_data.suggested_history_from_ecg(result) == []


@pytest.mark.parametrize("lead", ["V2", "V3", "aVL", "II"])
def test_an_inversion_in_any_other_lead_is_flagged_in_the_notes(lead):
    assert flags("observations", ["aVR: ST isoelectric, T inverted", f"{lead}: ST isoelectric, T inverted"])


@pytest.mark.parametrize(
    "said",
    [
        "Elevated risk of anterior infarction",
        "Elevated suspicion of inferior MI",
        "Elevated concern for anterior ischemia",
        "Elevated troponin recommended for anterior changes",
        "No LVH but elevated precordial voltages",
    ],
)
def test_a_vague_flag_does_not_replace_the_one_with_the_leads(said):
    ecg = {**reading(STE, V2_V4), "urgent_flags": [said]}
    found = merged(ecg, ecg, ecg)[0]["urgent_flags"]
    assert found[0].startswith("ST elevation in V2, V3, V4") and said in found


@pytest.mark.parametrize(
    ("key", "text", "expected"),
    [
        (STE, "V2-V4 no reciprocal changes", V2_V4),
        (STE, ["V2-V4 no reciprocal changes"], V2_V4),
        (STE, "II, III, aVF no reciprocal depression", INFERIOR),
        (STE, "V2-V4 absent reciprocal changes", V2_V4),
        (STE, "V2-V4 no T wave inversion", V2_V4),
        (STE, "V2-V4 normal T waves", V2_V4),
        (STD, "V4-V6 no T wave inversion", ["V4", "V5", "V6"]),
        (TWI, "V2, V3, V4 no ST depression", V2_V4),
        (STE, "Reciprocal depression in I and aVL with ST elevation in II, III, aVF", INFERIOR),
        (STE, "ST depression in aVL and ST elevation in II, III, aVF", INFERIOR),
        (STE, "T wave inversion in III and ST elevation in V2, V3, V4", V2_V4),
        (STD, "ST elevation in aVR and ST depression in V4, V5, V6", ["V4", "V5", "V6"]),
        (TWI, "ST elevation in aVR and T wave inversion in V4, V5, V6", ["V4", "V5", "V6"]),
        (STE, "ST elevation in V2 with reciprocal depression in III, aVF", ["V2"]),
        (STE, "ST elevation in I, reciprocal depression in II, III", ["I"]),
        (STE, "ST elevation, T wave inversion in V2-V4", V2_V4),
        (STE, "ST elevation, reciprocal changes: V2, V3, V4", V2_V4),
        (STD, "ST depression, T wave inversion in V4-V6", ["V4", "V5", "V6"]),
        (STD, "Reciprocal to anterior ST elevation: III, aVF", ["III", "aVF"]),
        (TWI, "ST elevation V2-V4 with terminal T wave inversion", V2_V4),
        (TWI, "Reciprocal in III, aVF", ["III", "aVF"]),
        (STE, "V2, V3, V4, V5 normal", V2_V4),
        (STE, "V2, V3, V4, V5 isoelectric", V2_V4),
        (STE, "V2, V3, V4, V5 0 mm", V2_V4),
        (STE, "II, III, aVF: none", []),
        (STE, "No reciprocal depression in III, aVF", []),
        (STE, "No inferior, lateral or anterior ST elevation.", []),
        (STE, "No Q waves, ST elevation or T wave inversion.", []),
        (TWI, "No peaked, flattened or inverted T waves.", []),
    ],
)
def test_the_leads_of_a_list(key, text, expected):
    assert leads_in(text, key) == expected


@pytest.mark.parametrize(
    ("rhythms", "kept", "votes"),
    [
        (["Sinus tachycardia", "VTach", "Ventricular tachycardia"], "VTach", {"sinus": 1, "vt": 2}),
        (["Coarse VFib", "V-fib", "Asystole"], "Coarse VFib", {"vf": 2, "asystole": 1}),
        (
            ["Asystole", "Idioventricular rhythm", "Idioventricular rhythm"],
            "Idioventricular rhythm",
            {"asystole": 1, "idioventricular": 2},
        ),
        (["", "Asystole", "Asystole"], "Asystole", {"not stated": 1, "asystole": 2}),
        (["", "", "Asystole"], "Asystole", {"not stated": 2, "asystole": 1}),
        (
            ["Ectopic atrial rhythm", "Torsades de pointes", "Torsades"],
            "Torsades de pointes",
            {"atrial": 1, "torsades": 2},
        ),
        (["Parasystole", "Dual rhythm", "dual rhythm."], "Dual rhythm", {"parasystole": 1, "dual rhythm": 2}),
        (["NSR", "Normal sinus rhythm", "A fib"], "NSR", {"sinus": 2, "af": 1}),
        (["CHB", "AV-block III", "AFL"], "CHB", {"avblock": 2, "flutter": 1}),
        (["PSVT", "Paroxysmal SVT", "Normal sinus rhythm"], "PSVT", {"svt": 2, "sinus": 1}),
        (
            ["Normal sinus rhythm", "Absent P waves consistent with atrial fibrillation", "Atrial fibrillation"],
            "Absent P waves consistent with atrial fibrillation",
            {"sinus": 1, "af": 2},
        ),
        (["Lack of P waves suggests atrial fibrillation"] * 2, None, {"af": 2}),
        (["Absence of P waves suggests atrial fibrillation"] * 2, None, {"af": 2}),
    ],
)
def test_the_rhythm_of_most_readings_is_shown(rhythms, kept, votes):
    result, meta = merged(*[{**reading(), "rhythm": r} for r in rhythms])
    assert meta["rhythm_votes"] == votes
    assert meta["disagreement"] is (len(votes) > 1)
    assert kept is None or result["rhythm"] == kept


@pytest.mark.parametrize(
    "readings",
    [
        [("Idioventricular rhythm", None), ("Asystole", 0), ("Idioventricular rhythm", None)],
        [("Torsades de pointes", None), ("Ectopic atrial rhythm", 70), ("Torsades de pointes", None)],
    ],
)
def test_no_rate_is_taken_from_another_unclassified_rhythm(readings):
    result, meta = merged(*[{**reading(), "rhythm": r, "rate_bpm": rate} for r, rate in readings])
    assert result["rate_bpm"] is None and "heart rate" in meta["note"] and meta["disagreement"] is True


def test_a_qtc_in_seconds_is_the_same_as_one_in_ms():
    result, meta = merged(*[{**reading(), "qtc_ms": v} for v in (440, 0.44, 0.44)])
    assert result["qtc_ms"] == 440 and meta["disagreement"] is False


ORDINARY = {
    "conduction": [
        "Normal",
        "Normal (PR 160 ms, QRS 90 ms)",
        "PR 160 ms, QRS 90 ms, normal",
        "Normal PR (160 ms) and QRS (90 ms)",
        "No conduction disturbance",
        "No first, second or third degree AV block",
        "QRS narrow (<120 ms), no bundle branch block",
    ],
    "p_waves": [
        "Normal",
        "Each QRS preceded by a P wave",
        "Present, consistent with sinus rhythm",
        "Clear P waves",
        "Upright, no notching or peaking",
        "No ectopic P waves",
        "Present before each QRS, no fibrillatory waves",
        "No P wave enlargement, upright in II",
    ],
    "q_waves": [
        "None",
        "There are no pathological Q waves",
        "No Q waves in any lead",
        "Pathological Q waves absent",
        "Pathological Q waves: none",
        "Pathological Q waves: no.",
        "Pathological Q waves are not seen in any lead.",
        "No pathological Q waves to suggest prior infarction",
        "Small non-pathological q in III",
    ],
    "t_waves": [
        "Normal",
        "Upright in all leads",
        "Upright, inverted in aVR",
        "Normal T waves, not peaked or flattened",
        "No abnormal T waves",
        "No T wave inversion",
    ],
    "st_segments": [
        "Isoelectric in all leads",
        "Normal",
        "No ST elevation or depression",
        "At baseline, no deviation",
        "No significant ST changes",
        "No abnormal ST segments",
    ],
    "hypertrophy": [
        "None",
        "Criteria for LVH or RVH not met",
        "Sokolow-Lyon criteria not met",
        "No high voltage",
        "LVH or RVH not seen",
        "LVH and RVH are absent",
        "LVH: criteria not met",
        "No atrial or ventricular hypertrophy",
    ],
}


@pytest.mark.parametrize("key", ORDINARY)
def test_ordinary_normal_wordings_never_disagree(key):
    for one in ORDINARY[key]:
        for other in ORDINARY[key]:
            _, meta = merged(reading(key, one), reading(key, one), reading(key, other))
            assert not meta["disagreement"], (one, other, meta["note"])


@pytest.mark.parametrize(
    ("key", "first", "text"),
    [
        ("p_waves", "Upright in II, no retrograde P waves", "No P waves visible"),
        ("p_waves", "P waves present before each QRS, no fibrillatory waves", "Absent"),
        ("p_waves", "No P wave enlargement, upright in II", "P waves absent"),
        ("p_waves", "Normal", "Negative in II, III, aVF"),
        ("p_waves", "Normal", "Inverted in aVR and II"),
        ("p_waves", "Normal", "Sawtooth pattern"),
        ("p_waves", "Normal", "Regular, no relation to QRS"),
        ("hypertrophy", "None", "Voltage criteria met"),
        ("q_waves", "None", "Poor R wave progression"),
        ("conduction", "Normal", "Accessory pathway conduction"),
        ("conduction", "Normal", "iRBBB"),
        ("conduction", "Normal", "2:1 AV conduction"),
        ("conduction", "Normal", "P waves dissociated from QRS"),
        ("conduction", "Normal", "No AV conduction"),
        ("conduction", "Normal", "AV conduction absent"),
        ("conduction", "No first, second or third degree AV block", "Third-degree AV block"),
        ("hypertrophy", "None", "Present"),
        ("t_waves", "Normal", "Flattened in V5-V6"),
        ("t_waves", "Upright in all leads", "Tall peaked T waves in V2-V4"),
        ("t_waves", "Normal", "Nonspecific T wave changes"),
        ("st_segments", "Isoelectric in all leads", "Nonspecific ST changes in the lateral leads"),
        ("st_segments", "Isoelectric", "Concave up in V2-V5, early repolarisation"),
        ("hypertrophy", "Criteria for LVH or RVH not met", "LVH by voltage criteria"),
    ],
)
def test_a_finding_of_two_readings_is_shown_as_a_disagreement(key, first, text):
    result, meta = merged(*[reading(key, t) for t in (first, text, text)])
    assert text in result[key] and meta["disagreement"] is True


@pytest.mark.parametrize("text", ["PR 280 ms, normal QRS", "QRS 160 ms, PR normal", "Conduction by a second route"])
def test_words_this_code_cannot_judge_are_shown_and_not_called_consistent(text):
    result, meta = merged(*[reading("conduction", t) for t in ("Normal", text, text)])
    assert text in result["conduction"]
    consistent, _, other = meta["note"].partition("The wording differs on ")
    assert other.startswith("conduction") and "conduction" not in consistent
    assert meta["worded_differently"] == ["conduction"]
    assert meta["disagreement"] is False


@pytest.mark.parametrize(
    "said",
    [
        "QT/QTc 440/540 ms.",
        "QT/QTc: 400/510.",
        "QTc increased from 410 to 520 ms.",
        "QTc was 410, now 520 ms.",
        "QTc=0.520.",
        "Corrected QT interval is 520 ms.",
        "QTc appears to be prolonged.",
        "QT-prolongation.",
        "QT, QTc both prolonged.",
        "QTc elongated.",
    ],
)
def test_the_corrected_qt_is_the_one_that_counts(said):
    found = cardio_data.suggested_history_from_ecg(merged(reading(value=f"Sinus rhythm at 72 bpm. {said}"))[0])
    assert [s["finding"] for s in found] == ["Prolonged QT"]


@pytest.mark.parametrize(
    "text", ["Q waves leads 2, 3, aVF", "Q waves in L2, L3, aVF", "Diffuse Q waves", "Q waves present"]
)
def test_q_waves_with_other_lead_names_suggest_the_history(text):
    found = cardio_data.suggested_history_from_ecg(merged(reading("q_waves", text))[0])
    assert [s["finding"] for s in found] == ["Ischemic / prior-MI pattern"]


@pytest.mark.parametrize("change", ["ST elevation", "ST depression", "T wave inversion", "Inverted"])
@pytest.mark.parametrize("between", [" ", " - ", "/ ", " / "])
def test_a_long_list_of_leads_is_read_at_once(change, between):
    """Each further lead once doubled the time: a list of 30 would have stopped the whole API for minutes."""
    started = time.perf_counter()
    flags("st_segments", f"{change} " + between.join(["V1", "V2", "V3", "V4", "V5", "V6"] * 3 + ["V1", "V2", "V3"]))
    assert time.perf_counter() - started < 1
