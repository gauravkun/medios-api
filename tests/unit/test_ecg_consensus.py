"""Three ECG readings merged into one: what two of them say is never lost without a word. Synthetic readings only."""

import copy
import os
import time

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27018")
os.environ.setdefault("DB_NAME", "medios_test_unit")

import pytest  # noqa: E402

from app.api.routers.ecg import _tidy  # noqa: E402
from app.data import cardio_data  # noqa: E402

pytestmark = pytest.mark.unit


def reading(**fields) -> dict:
    normal = {
        "rhythm": "Sinus rhythm",
        "st_segments": "Isoelectric in all leads",
        "t_waves": "Normal",
        "conduction": "Normal",
        "ischemia": {"assessable": True, "st_elevation_leads": []},
    }
    return copy.deepcopy({**normal, **fields})


def merged(*passes: dict) -> tuple[dict, dict]:
    result, meta = cardio_data.merge_ecg_passes([_tidy(copy.deepcopy(p)) for p in passes])
    return cardio_data.enforce_ischemia_safety(result), meta


def findings(**fields) -> list[str]:
    return [s["finding"] for s in cardio_data.suggested_history_from_ecg(merged(reading(**fields))[0])]


@pytest.mark.parametrize(
    ("rhythms", "kept", "votes"),
    [
        (
            ["Supraventricular tachycardia", "Ventricular tachycardia", "Ventricular tachycardia"],
            "Ventricular tachycardia",
            {"svt": 1, "vt": 2},
        ),
        (
            ["SVT at 180 bpm", "Normal sinus rhythm", "Normal sinus rhythm"],
            "Normal sinus rhythm",
            {"svt": 1, "sinus": 2},
        ),
        (
            ["Sinus rhythm (not atrial fibrillation)", "Atrial fibrillation", "Atrial fibrillation"],
            "Atrial fibrillation",
            {"sinus": 1, "af": 2},
        ),
        (
            ["Sinus rhythm with no AV block", "Complete heart block", "Complete heart block"],
            "Complete heart block",
            {"sinus": 1, "avblock": 2},
        ),
        (["Sinus rhythm, no atrial fibrillation", "Sinus rhythm", "Sinus rhythm"], None, {"sinus": 3}),
        (["AF with rapid ventricular response", "Atrial fibrillation", "Afib"], None, {"af": 3}),
        (["VF", "Ventricular fibrillation", "Ventricular fibrillation"], None, {"vf": 3}),
        (["NSVT", "VT", "Wide-complex tachycardia"], None, {"vt": 3}),
        (["No P waves, atrial fibrillation", "Atrial fibrillation", "AF"], None, {"af": 3}),
        (["VT cannot be excluded", "VT", "VT"], None, {"vt": 3}),
        (
            ["Atrial fibrillation, not sinus rhythm", "Not affected by artefact, sinus", "Sinus"],
            None,
            {"af": 1, "sinus": 2},
        ),
    ],
)
def test_the_rhythm_is_the_one_a_reading_states(rhythms, kept, votes):
    result, meta = merged(*[reading(rhythm=r) for r in rhythms])
    assert meta["rhythm_votes"] == votes
    assert meta["disagreement"] is (len(votes) > 1)
    assert kept is None or result["rhythm"] == kept


@pytest.mark.parametrize(
    "block",
    [
        "3rd-degree AV block",
        "2nd-degree AV block",
        "2:1 AV block",
        "High-grade AV block",
        "AV dissociation",
        "Bifascicular block",
        "Trifascicular block",
        "Intraventricular conduction delay",
        "PR prolonged at 240 ms",
        "Normal PR with a wide QRS",
        "Accessory pathway conduction",
        "Not assessable",
        "Not normal",
        "AV conduction not 1:1",
    ],
)
def test_what_two_readings_say_about_conduction_is_kept(block):
    result, meta = merged(reading(), reading(conduction=block), reading(conduction=block))
    assert block in result["conduction"]
    assert meta["disagreement"] and "conduction" in meta["note"]
    assert not merged(*[reading(conduction=block)] * 3)[1]["disagreement"]


@pytest.mark.parametrize(
    "texts",
    [
        ["Normal", "Normal PR, QRS and QTc intervals", "No AV block, no bundle branch block"],
        ["None", "Intact AV conduction", "1:1 AV conduction, narrow QRS, no delay"],
        ["", None, "No conduction abnormality"],
        ["PR 160 ms, QRS 90 ms", "PR 158 ms, QRS 92 ms", "PR 162 ms, QRS 88 ms"],
        ["Third-degree AV block", "3rd-degree AV block", "Complete heart block"],
        ["First-degree AV block", "1st-degree AV block", "Prolonged PR interval"],
        ["Normal", "PR 160 ms, QRS 90 ms", "PR 150, QRS 88"],
        ["Normal", "QRS 84 ms", "PR 160 ms, constant; QRS 90 ms"],
        ["Normal", "PR 0.16 s, QRS 0.08 s", "Normal PR interval (160 ms) and narrow QRS (90 ms)"],
    ],
)
def test_the_same_conduction_in_other_words_is_no_disagreement(texts):
    assert not merged(*[reading(conduction=t) for t in texts])[1]["disagreement"]


FIRST = {"rate_bpm": 72, "qtc_ms": None, "q_waves": "None", "p_waves": "Normal", "hypertrophy": "None"}
OTHERS = {
    "rate_bpm": 38,
    "qtc_ms": 560,
    "q_waves": "Pathological Q waves in II, III, aVF",
    "p_waves": "Absent",
    "hypertrophy": "LVH by voltage",
}


def test_what_two_of_three_readings_wrote_in_the_other_fields_is_kept():
    result, meta = merged(reading(**FIRST), reading(**OTHERS), reading(**OTHERS))
    assert result["rate_bpm"] == 38 and result["qtc_ms"] == 560
    for key in ("q_waves", "p_waves", "hypertrophy"):
        assert OTHERS[key] in result[key]
    assert meta["disagreement"] is True
    for said in ("72", "38", "Pathological Q waves in II, III, aVF", "Absent", "LVH by voltage"):
        assert said in meta["note"]
    suggested = [s["finding"] for s in cardio_data.suggested_history_from_ecg(result)]
    assert "Prolonged QT" in suggested and "Ischemic / prior-MI pattern" in suggested


@pytest.mark.parametrize(
    ("key", "first", "text"),
    [
        ("q_waves", "None", "Q waves V1-V3, normal in lateral leads"),
        ("q_waves", "None", "Pathological Q waves, poor R wave progression"),
        ("q_waves", "None", "Pathological Q waves, otherwise normal"),
        ("q_waves", "None", "Small q in V6, deep Q waves in II, III, aVF"),
        ("q_waves", "None", "Loss of septal q waves"),
        ("conduction", "Normal", "PR 280 ms, normal QRS"),
        ("conduction", "Normal", "Normal QRS and PR 280 ms"),
        ("conduction", "Normal", "QRS 160 ms, PR normal"),
        ("conduction", "Normal", "PR 280 ms, no bundle branch block"),
        ("conduction", "Normal", "Left axis deviation, normal PR"),
        ("conduction", "Normal", "Epsilon wave, normal intervals"),
        ("p_waves", "Normal", "Regular P waves at 100/min, unrelated to QRS"),
        ("p_waves", "Normal", "P waves seen at 90/min, QRS at 35/min"),
        ("p_waves", "Normal", "Present; march through the QRS complexes"),
        ("p_waves", "Normal", "Inverted in aVR and II"),
        ("hypertrophy", "None", "Tall R in V1, no LVH"),
    ],
)
def test_a_normal_word_next_to_a_finding_does_not_hide_it(key, first, text):
    result, meta = merged(*[reading(**{key: t}) for t in (first, text, text)])
    assert text in result[key]
    assert meta["disagreement"] or "The wording differs on" in meta["note"]


ASYSTOLE, SINUS, BLOCK = "Asystole", "Normal sinus rhythm", "Complete heart block"


@pytest.mark.parametrize(
    ("readings", "rate", "said"),
    [
        ([(ASYSTOLE, 0), (ASYSTOLE, 0), (SINUS, 72)], 0, "0, 0, 72 bpm"),
        ([(ASYSTOLE, 0), (ASYSTOLE, 0), (ASYSTOLE, 10)], 0, ""),
        ([(BLOCK, 38), (SINUS, 72)], 38, "38, 72 bpm"),
        ([(BLOCK, 38), (BLOCK, 40), (SINUS, 72)], 40, "38, 40, 72 bpm"),
        ([(BLOCK, None), (BLOCK, 38), (SINUS, 72)], 38, "38, 72 bpm"),
        ([(BLOCK, None), (SINUS, 72)], None, "72 bpm"),
        ([(SINUS, 72), (SINUS, 38), (SINUS, 38)], 38, "38, 38, 72 bpm"),
        ([(SINUS, None), (SINUS, "72 bpm"), (SINUS, 74)], 72, ""),
    ],
)
def test_the_rate_is_that_of_the_rhythm_shown(readings, rate, said):
    result, meta = merged(*[reading(rhythm=rhythm, rate_bpm=value) for rhythm, value in readings])
    assert (result["rhythm"], result["rate_bpm"]) == (readings[0][0], rate)
    assert said in meta["note"]
    assert meta["disagreement"] is bool(said)


def test_a_qtc_of_0_is_not_a_measurement():
    result, meta = merged(*[reading(qtc_ms=value) for value in (0, 0, 560)])
    assert result["qtc_ms"] == 560 and meta["disagreement"] is False


def test_leads_given_as_text_and_as_a_list_are_the_same_leads():
    leads = ["V2", "V3", "V4"]
    passes = [reading(ischemia={"assessable": True, "st_elevation_leads": x}) for x in (leads, "", leads)]
    passes[1]["ischemia"]["st_elevation_leads"] = "ST elevation and T wave inversion in V2-V4"
    result, meta = merged(*passes)
    assert result["ischemia"]["st_elevation_leads"] == leads and meta["disagreement"] is False


@pytest.mark.parametrize("key", ["conduction", "q_waves"])
@pytest.mark.parametrize("text", ["1" * 16000, "Q wave in V2 " * 1230])
def test_a_long_repeated_text_is_compared_in_good_time(key, text):
    started = time.perf_counter()
    result, _ = merged(*[reading(**{key: text})] * 3)
    cardio_data.suggested_history_from_ecg(result)
    assert time.perf_counter() - started < 5


@pytest.mark.parametrize(
    ("key", "values", "differ"),
    [
        ("rate_bpm", [72, 75, 70], False),
        ("rate_bpm", [72, None, "74 bpm"], False),
        ("rate_bpm", [72, 90, 72], True),
        ("qtc_ms", [410, 430, 425], False),
        ("qtc_ms", [410, 480, 420], True),
        ("qtc_ms", ["410", None, True], False),
        ("q_waves", ["None", "No pathological Q waves", "Small septal q waves in I, aVL (normal)"], False),
        ("q_waves", ["Q waves in V1-V3", "Pathological Q waves V1, V2, V3", "Q waves V1-3"], False),
        ("q_waves", ["Q waves in V1-V3", "None", "None"], True),
        ("q_waves", ["Q waves in V1-V3", "Q waves in II, III, aVF", "Q waves in V1-V3"], True),
        ("p_waves", ["Normal", "Upright in II, one before every QRS", "Present"], False),
        ("p_waves", ["Absent", "No P waves", "No consistent P waves, fibrillatory baseline"], False),
        ("p_waves", ["Normal", "Normal", "No consistent P waves"], True),
        ("p_waves", ["Normal", "Not assessable", "Normal"], True),
        ("p_waves", ["Normal", "Present but not before every QRS", "Normal"], True),
        ("p_waves", ["Normal", "Seen in lead II", "Regular"], False),
        ("p_waves", ["Normal", "Upright in II, biphasic in V1", "Biphasic in V1 (normal), upright in II"], False),
        ("p_waves", ["Normal", "Not enlarged, upright in II", "Clearly identifiable"], False),
        ("p_waves", ["Normal", "Normal; not peaked or notched", "Uniform morphology, one per QRS"], False),
        ("p_waves", ["Normal", "No abnormal P waves", "No P wave abnormality"], False),
        ("q_waves", ["None", "Narrow q waves in V5-V6", "Isolated Q in III (non-significant)"], False),
        ("q_waves", ["None", "Q waves in III, normal variant", "Tiny q waves in III, aVF, not significant"], False),
        ("q_waves", ["None", "Pathological Q waves inferiorly", "None"], True),
        ("hypertrophy", ["None", "No LVH; LAE", "None"], True),
        ("hypertrophy", ["None", "Does not meet LVH criteria", "None"], False),
        ("hypertrophy", ["None", "No LVH", "Voltage criteria for LVH not met"], False),
        ("hypertrophy", ["LVH by voltage", "Left ventricular hypertrophy", "LVH"], False),
        ("hypertrophy", ["LVH", "RVH", "LVH"], True),
        ("hypertrophy", [None, "None", ""], False),
    ],
)
def test_the_other_fields_are_compared_by_what_they_say(key, values, differ):
    assert merged(*[reading(**{key: v}) for v in values])[1]["disagreement"] is differ


@pytest.mark.parametrize("assessable", [None, 0, False, True])
def test_st_elevation_with_a_lead_is_flagged_whatever_assessable_says(assessable):
    blurred = reading(
        ischemia={"assessable": assessable, "st_elevation_leads": []},
        st_segments="ST elevation of 3 mm in V2-V4, tracing slightly blurred",
    )
    assert merged(blurred, blurred, blurred)[0]["urgent_flags"][0].startswith("ST elevation")


@pytest.mark.parametrize(
    "text", ["Not assessable", "ST elevation cannot be excluded", "ST elevation in V2-V4 cannot be assessed"]
)
def test_an_unreadable_tracing_without_a_named_change_raises_no_flag(text):
    blurred = reading(ischemia={"assessable": False, "st_elevation_leads": []}, st_segments=text)
    assert merged(blurred, blurred, blurred)[0]["urgent_flags"] == []


@pytest.mark.parametrize(
    "fields",
    [
        {"rapid_read": "Normal sinus rhythm at 72 bpm, normal axis, QTc 410 ms."},
        {"rapid_read": "Normal sinus rhythm, normal PR, QRS and QTc."},
        {"rapid_read": "QTc not prolonged"},
        {"rapid_read": "QTc within normal limits"},
        {"rapid_read": "QTc 410ms"},
        {"rapid_read": "QTc 0.41 s"},
        {"rapid_read": "QTc <480 ms"},
        {"rapid_read": "QTc normal. Paper speed 500"},
        {"rapid_read": "QTc does not appear prolonged"},
        {"rapid_read": "No prolongation of the QT interval"},
        {"q_waves": "Normal septal Q waves"},
        {"q_waves": "Small septal q waves in I, aVL, V5-V6 (normal)"},
        {"q_waves": "None pathological"},
        {"q_waves": "Non-pathological Q waves in III"},
        {"q_waves": "No Q waves in II, III, aVF"},
        {"rapid_read": "Normal sinus rhythm, Q waves in III are small and normal"},
        {"conduction": "First-degree AV block, PR prolonged at 240 ms"},
        {"t_waves": "Inverted in aVR"},
        {"ischemia": {"t_inversion_leads": ["aVR", "V1"]}},
    ],
)
def test_a_normal_ecg_suggests_no_history(fields):
    assert findings(**fields) == []


@pytest.mark.parametrize(
    ("fields", "title"),
    [
        ({"qtc_ms": "520"}, "Prolonged QT"),
        ({"qtc_ms": "520 ms"}, "Prolonged QT"),
        ({"qtc_ms": 470}, "Prolonged QT"),
        ({"rapid_read": "QTc 560 ms"}, "Prolonged QT"),
        ({"rapid_read": "QTc is markedly prolonged"}, "Prolonged QT"),
        ({"rapid_read": "QT prolongation"}, "Prolonged QT"),
        ({"rapid_read": "QTc=520ms"}, "Prolonged QT"),
        ({"rapid_read": "QTc 480ms"}, "Prolonged QT"),
        ({"rapid_read": "QTc 0.52 s"}, "Prolonged QT"),
        ({"rapid_read": "QTc by Fridericia is 512 ms"}, "Prolonged QT"),
        ({"rapid_read": "QT interval appears prolonged"}, "Prolonged QT"),
        ({"rapid_read": "QTc borderline prolonged"}, "Prolonged QT"),
        ({"rapid_read": "Prolongation of the QT interval"}, "Prolonged QT"),
        ({"rapid_read": "Prolonged QTc interval"}, "Prolonged QT"),
        ({"urgent_flags": ["Prolonged PR and QTc intervals"]}, "Prolonged QT"),
        ({"q_waves": "Pathological in II, III, aVF"}, "Ischemic / prior-MI pattern"),
        ({"q_waves": "Q waves in V1-V3"}, "Ischemic / prior-MI pattern"),
        ({"q_waves": "Q waves in the inferior leads"}, "Ischemic / prior-MI pattern"),
        ({"q_waves": "Septal Q waves in V1-V3"}, "Ischemic / prior-MI pattern"),
        ({"rapid_read": "Normal sinus rhythm, Q waves in II, III, aVF"}, "Ischemic / prior-MI pattern"),
        ({"rapid_read": "Q waves in II, III, aVF, normal axis"}, "Ischemic / prior-MI pattern"),
        ({"other_findings": ["Abnormal Q waves"]}, "Ischemic / prior-MI pattern"),
        ({"t_waves": "Inverted in V2-V4"}, "Ischemic / prior-MI pattern"),
    ],
)
def test_a_stated_finding_suggests_its_history(fields, title):
    assert findings(**fields) == [title]


@pytest.mark.parametrize(
    "first",
    [
        "No pathological Q waves",
        "No Q waves",
        "No significant Q waves",
        "No abnormal Q waves seen",
        "Normal septal Q waves",
    ],
)
@pytest.mark.parametrize("text", ["Q waves in V1-V4", "Pathological Q waves in II, III, aVF"])
def test_a_first_reading_without_q_waves_does_not_hide_the_suggested_history(first, text):
    result, _ = merged(*[reading(q_waves=t) for t in (first, text, text)])
    assert [s["finding"] for s in cardio_data.suggested_history_from_ecg(result)] == ["Ischemic / prior-MI pattern"]
