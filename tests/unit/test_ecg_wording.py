"""ECG wording, second set: elevation said in other words, plain denials, and leads given as text. Synthetic wording only."""

import copy
import os
import time

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27018")
os.environ.setdefault("DB_NAME", "medios_test_unit")

import pytest  # noqa: E402

from app.api.routers.ecg import _tidy  # noqa: E402
from app.data import cardio_data  # noqa: E402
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


def flags(ischemia: dict | None = None, **fields) -> list[str]:
    ecg = copy.deepcopy({**NORMAL, **fields})
    ecg["ischemia"].update(ischemia or {})
    result, _ = cardio_data.merge_ecg_passes([_tidy(copy.deepcopy(ecg)) for _ in range(3)])
    return cardio_data.enforce_ischemia_safety(result)["urgent_flags"]


def in_field(field: str, text: str) -> list[str]:
    return flags({"summary": text}) if field == "summary" else flags(**{field: text})


@pytest.mark.parametrize("field", ["summary", "st_segments", "rapid_read"])
@pytest.mark.parametrize(
    "text",
    [
        "ST segments are significantly elevated in V2-V4.",
        "ST segments markedly elevated in leads V1 to V4.",
        "ST segments appear elevated in V2-V4.",
        "The ST segments in V2-V4 are elevated by 3 mm.",
        "ST segments in leads II, III and aVF are elevated.",
        "ST segments: elevated 2 mm in V2-V4.",
        "ST segments normal in the limb leads, elevated in V2-V4",
        "ST: 2 mm elevation in II, III, aVF.",
        "Marked STE V2-V4.",
        "STE V2-V4.",
        "J point elevation in V2-V4.",
        "ST-T elevation in V2-V4.",
        "ST changes: elevation in II, III, aVF.",
        "Tombstoning in V2-V4.",
        "V2-V4: 3 mm elevation.",
        "Isoelectric in limb leads, elevated in V2-V4.",
        "Isoelectric except for 2 mm elevation in V2-V4.",
        "2 mm elevation in II, III, aVF; reciprocal depression in aVL.",
        "No ST elevation in II, III, aVF; 3 mm in V2-V4.",
        "No ST elevation in limb leads; V2-V4 elevated 3 mm.",
        "No ST elevation in the inferior leads; however, V2-V4 demonstrate 3 mm.",
        "ST elevation is not seen in the limb leads; it is present in V2-V4.",
        "ST elevation is not seen in the limb leads. It is present in V2-V4 (3 mm).",
        "No Q waves and 2 mm elevation in V2-V4.",
        "Normal PR, QRS and QTc, elevation in V2-V4.",
        "ST elevation has partially resolved.",
        "ST elevation has not resolved.",
        "ST elevation resolved in the inferior leads but persists in V2-V4.",
        "ST elevation: 0 mm in limb leads, 3 mm in V2-V4.",
        "STEMI not excluded.",
        "None of the leads are isoelectric, diffuse ST elevation",
        "Nothing to exclude STEMI",
        "Checked for ST elevation: absent in limb leads, present in V2-V4",
        "Checked for ST elevation: 3 mm in V2",
        "No ST depression, ST elevation",
        "No significant change (ST elevation)",
        "STEs in V2-V4",
        "ST\u2191 in V2-V4",
        "Never seen before ST elevation in V2",
        "None of the ST elevation has resolved",
        "No ectopy, possible ST elevation",
        "Checked for ischemia and there is ST elevation",
        "No ST elevation in limb leads. Up to 2 mm in V3",
    ],
)
def test_st_elevation_said_in_other_words(field, text):
    assert any("ST elevation" in flag for flag in in_field(field, text))


@pytest.mark.parametrize("field", ["summary", "st_segments", "rapid_read"])
@pytest.mark.parametrize(
    "text",
    [
        # What the tracing was checked for, with an answer
        "Patient assessed for chest pain with ST elevation in V2-V4.",
        "Screened for STEMI with ST elevation in V2-V4.",
        "Tracing checked for quality and ST elevation in V2-V4 is significant.",
        "Checked for ST depression, ST elevation in V2-V4.",
        # Another finding is the one that is absent
        "Marked ST elevation and P waves are absent.",
        "Marked ST elevation and P waves are not visible.",
        "ST elevation and septal R waves are absent.",
        "ST elevation and absent R waves.",
        "No reciprocal ST depression, ST elevation in V2-V4.",
        # A denial that is not about the finding itself
        "Thrombolysis has failed to resolve ST elevation in V2-V4.",
        "None of the prior tracings showed the anterior ST elevation.",
        "None of the criteria exclude acute STEMI.",
        "ST elevation excluded early repolarisation.",
        # Denied for the other leads only
        "No ST elevation outside V2-V4",
        "No ST elevation beyond V2-V4",
        "No further ST elevation beyond that already seen in V2-V4",
        "No ST elevation other than in V2-V4",
        "ST elevation (none in V5-V6)",
        # Other names
        "Upward ST displacement of 3 mm in V2-V4",
        "Features suggestive of acute anterior wall myocardial infarction",
        "Acute inferior myocardial infarction",
    ],
)
def test_stated_st_elevation_is_not_taken_for_a_denial(field, text):
    assert any("ST elevation" in flag for flag in in_field(field, text))


@pytest.mark.parametrize(
    "text",
    [
        "I: isoelectric, II: +2 mm, III: +3 mm, aVF: +2 mm.",
        "II, III, aVF: +2 mm; I, aVL: -1 mm.",
        "Limb leads isoelectric; elevated anteriorly",
        "Elevation of 3 mm, anterior",
    ],
)
def test_in_the_st_field_the_words_st_are_not_needed(text):
    assert flags(st_segments=text)[0].startswith("ST elevation")


def test_st_elevation_only_in_the_notes_is_flagged():
    notes = ["Rhythm strip: regular", "V2: ST elevation +3 mm", "V3: ST elevation +3 mm"]
    assert flags(observations=notes)[0].startswith("ST elevation")
    assert flags(observations="V2: ST elevation +3 mm")[0].startswith("ST elevation")


@pytest.mark.parametrize(
    "note",
    [
        "Checked for ST elevation in II, III, aVF",
        "Looked for reciprocal ST depression in I and aVL: none",
        "ST segments: I 0 mm, II 0 mm, III 0 mm",
        "ST elevation in II, III, aVF: none",
        "ST elevation in V1-V6 is absent",
        "P waves upright in II, inverted in aVR",
        "V1-V6: no elevation, no depression",
        "Heart rate not elevated. No ST changes, QTc not elevated",
        "No ST changes. Elevated heart rate at 105 bpm",
        "PR segment is not depressed",
    ],
)
def test_ordinary_notes_raise_no_alarm(note):
    assert flags(observations=["Rhythm strip: regular", note]) == []


@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("st_segments", "ST segments are markedly depressed in V4-V6"),
        ("st_segments", "The ST segments in V4-V6 are depressed by 2 mm."),
        ("st_segments", "V4: -2 mm, V5: -2 mm"),
        ("t_waves", "T waves deeply inverted in V2-V4"),
        ("t_waves", "T waves: inverted in V1-V4"),
        ("t_waves", "TWI in V2-V4"),
        ("t_waves", "T waves are normal in the limb leads, inverted in V2-V4"),
        ("t_waves", "Inverted in V2-V4"),
        ("t_waves", "T wave inversion in aVR and V1-3"),
        ("t_waves", "T wave inversion in aVR and the inferior leads"),
        ("t_waves", "New T wave inversion in V1"),
        ("t_waves", "Deep T-wave inversion in V1"),
        ("t_waves", "T wave inversion from V1 onwards."),
        ("t_waves", "T wave inversion in V1 and beyond."),
        ("t_waves", "No T wave inversion except in aVR and V2-V4"),
    ],
)
def test_the_other_changes_said_in_other_words(field, text):
    for where in (field, "rapid_read") if text[0] in "ST" else (field,):
        found = in_field(where, text)
        assert len(found) == 1 and "may reflect ischemia" in found[0]


@pytest.mark.parametrize("field", ["summary", "st_segments", "rapid_read"])
@pytest.mark.parametrize(
    "text",
    [
        "None of the leads show ST elevation.",
        "None of the 12 leads demonstrates ST elevation, ST depression or T-wave inversion.",
        "Nothing to suggest STEMI.",
        "ST elevation: 0 mm.",
        "ST elevation: false.",
        "ST elevation and ST depression are both absent.",
        "ST elevation and ectopy are not seen",
        "No ST elevation, ST depression, T-wave inversion.",
        "No ST elevation, ST depression, T-wave inversion seen.",
        "Free of ST elevation, ST depression and T wave inversion.",
        "Nil ST elevation.",
        "Zero ST elevation.",
        "Lacks ST elevation or depression.",
        "Fails to show any ST elevation.",
        "STEMI ruled out.",
        "STEMI excluded.",
        "No concerning features (ST elevation, ST depression, T wave inversion).",
        "ST elevation has completely resolved.",
        "Previously noted ST elevation has resolved.",
        "ST elevation is no longer visible.",
        "Ischemia: none.",
        "Ischaemic changes are not seen.",
        "Ischemia unlikely.",
        "Ischemia is not evident.",
        "Nothing to suggest ischemia.",
        "ST segments are not significantly elevated or depressed.",
        "STEMI has been ruled out",
        "None of the ST segments are elevated",
        "STEMI in contiguous leads: none",
        "ST segment elevation is not a feature",
        "No arrhythmia, ST elevation or early repolarisation",
        "Hyperacute T waves are not seen",
        "No STEMI, ischemia, hyperacute T waves",
        "Inverted P waves in lead II, no ST elevation",
        # T-wave inversion in aVR, and in V1 with it, is normal.
        "T-wave inversion in aVR, a normal finding.",
        "T-wave inversion in aVR as expected.",
        "T-wave inversion in aVR, likely normal",
        "T wave inversion in aVR and V1 only, which is normal.",
        "No T wave inversions except in aVR, which is normal.",
        "No T-wave inversion apart from aVR (normal).",
        "T waves upright in I, II, V3-V6, inverted in aVR.",
        "T wave inversion in aVR, no ST elevation in V2-V4.",
        "Lead III: P inverted, T upright.",
        "Elevated baseline noise in V3, otherwise normal ST segments.",
        "Baseline wander with apparent elevated baseline in V3; ST isoelectric.",
        "Checked for ST elevation and depression in all leads",
        "Assessed for ST elevation, none found.",
        "Old inferior myocardial infarction",
        "Prior anterior infarct, age undetermined",
        "A normal ECG does not exclude acute myocardial infarction.",
    ],
)
def test_a_plain_denial_raises_no_alarm(field, text):
    assert in_field(field, text) == []


@pytest.mark.parametrize("leads", [["aVR"], ["aVR", "V1"], ["V1"], "aVR (normal)", "aVR only, physiological"])
def test_t_inversion_in_avr_and_v1_alone_is_normal(leads):
    assert flags({"t_inversion_leads": leads}) == []


def test_t_inversion_beyond_avr_and_v1_is_flagged_without_avr():
    assert flags({"t_inversion_leads": ["aVR", "V1", "V2"]})[0].startswith("T-wave inversion in V1, V2")


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("II, III, aVF: none", []),
        ("I, II, III: no; V1-V6: no", []),
        ("I, aVL isoelectric", []),
        ("V1-V6 isoelectric; I, aVL isoelectric", []),
        ("II, III, aVF - none", []),
        (["II, III, aVF: none", "V2: 3 mm"], ["V2"]),
        ("ST elevation is absent in II, III, aVF; seen in V2, V3", ["V2", "V3"]),
        ("None in II, III, elevation in V2-V4", ["V2", "V3", "V4"]),
        (["V2-V4 with reciprocal ST depression in II, III, aVF"], ["V2", "V3", "V4"]),
        ("V2-V4 (reciprocal depression in II, III, aVF)", ["V2", "V3", "V4"]),
        ("reciprocal depression in aVL, elevation in II, III, aVF", ["II", "III", "aVF"]),
        ({"V2": "3 mm (reciprocal to III)"}, ["V2"]),
        ({"V2": {"mm": 3}, "V3": {"mm": 2}, "V4": {"mm": 0}}, ["V2", "V3"]),
        ({"anterior": ["V2", "V3"], "reciprocal": ["III"]}, ["V2", "V3"]),
        ("all except aVR", [lead for lead in cardio_data.ECG_LEADS if lead != "aVR"]),
        ("ST elevation in all leads except aVR and V1", [x for x in cardio_data.ECG_LEADS if x not in ("aVR", "V1")]),
        # Not to be read as a list of leads without elevation
        ("V2, V3 elevation, V4 normal", ["V2", "V3"]),
        ("V2-V4, III isoelectric", ["V2", "V3", "V4"]),
        ("V2-V4, limb leads isoelectric", ["V2", "V3", "V4"]),
        ("V2 3 mm, V3 2 mm, V4 0 mm", ["V2", "V3"]),
        ("Isoelectric in all leads except V2-V4", ["V2", "V3", "V4"]),
        ("V2-V4 - normal elsewhere", ["V2", "V3", "V4"]),
        ("II, III, aVF, V1-V6: none", ["II", "III", "aVF"]),
        ("II, III, aVF and none in V5", ["II", "III", "aVF"]),
        ("V2, V3 and no elevation in V5-V6", ["V2", "V3"]),
        ("II, III, aVF - not V5", ["II", "III", "aVF"]),
        ("V2-V4 – not aVL", ["V2", "V3", "V4"]),
        # The T waves can share the leads
        ("II, III, aVF, ST elevation with T wave inversion in V2-V4", ["II", "III", "aVF", "V2", "V3", "V4"]),
        ("ST elevation and T wave inversion in V2-V4", ["V2", "V3", "V4"]),
        ("ST elevation with tall T waves in V2-V4", ["V2", "V3", "V4"]),
        ("Hyperacute T waves V2-V4", ["V2", "V3", "V4"]),
        ("ST elevation V2-V4, T wave inversion in III", ["V2", "V3", "V4"]),
    ],
)
def test_leads_named_as_free_of_elevation(given, expected):
    assert leads_in(copy.deepcopy(given)) == expected


def test_depression_and_inversion_lists_keep_their_own_leads():
    assert leads_in("ST depression in V4-V6 (reciprocal to elevation in III)", "st_depression_leads") == [
        "V4",
        "V5",
        "V6",
    ]
    assert leads_in("reciprocal depression in I, aVL", "st_depression_leads") == ["I", "aVL"]
    assert leads_in("T wave inversion V1-V3, ST depression in V5", "t_inversion_leads") == ["V1", "V2", "V3"]
    both = "ST depression and T wave inversion in V4-V6"
    assert leads_in(both, "st_depression_leads") == leads_in(both, "t_inversion_leads") == ["V4", "V5", "V6"]
    kept = _tidy(
        {"ischemia": {"st_depression_leads": "2 mm depression in V4, V5", "t_inversion_leads": "inverted in V2"}}
    )
    assert kept["ischemia"] == {"st_depression_leads": ["V4", "V5"], "t_inversion_leads": ["V2"]}


@pytest.mark.parametrize(
    ("flag", "nothing"),
    [
        ("No ST elevation, polymorphic VT or torsades suspected", False),
        ("No acute STEMI, ST depression or posterior MI suspected", False),
        ("No ST elevation, hyperkalaemia or tricyclic toxicity likely", False),
        ("No doubt about acute STEMI", False),
        ("No sign of recovery of ST elevation", False),
        ("No evidence of resolution of ST elevation", False),
        ("Without treatment this arrhythmia is dangerous", False),
        ("No prior ECG available to confirm whether ST elevation is new", False),
        ("No previous tracing, treat ST elevation as acute", False),
        ("No ST elevation, arrhythmia or heart block noted", True),
        ("Without ST elevation or acute ischemia", True),
        ("No sign of ischemia or arrhythmia", True),
    ],
)
def test_a_flag_that_starts_with_no_can_still_warn(flag, nothing):
    assert says_nothing(flag) is nothing
    assert (flag in flags(urgent_flags=[flag])) is not nothing


@pytest.mark.parametrize(
    "text",
    [
        "no ST elevation in V2, " * 700,
        "ST elevation" + " " * 16000 + "x",
        "no ST elevation and " * 800,
        "checked for ST elevation, " * 600,
        "ST elevation " + "and pauses " * 1500,
        "T wave inversion in aVR, " * 640,
        "QTc interval is " * 1000,
        "no findings (" * 1200,
        "V1" + ", 2, 3" * 2700,
        "all leads except aVR and " * 640 + "V1",
        "all leads except " * 940,
    ],
)
def test_a_long_repeated_answer_does_not_block_the_server(text):
    started = time.perf_counter()
    result, _ = cardio_data.merge_ecg_passes(
        [_tidy({"rhythm": text, "st_segments": text, "ischemia": {"st_elevation_leads": text}}) for _ in range(3)]
    )
    cardio_data.suggested_history_from_ecg(result)
    assert time.perf_counter() - started < 6
