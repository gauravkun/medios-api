"""ECG wording, fourth set: what an independent check of the rules found. Synthetic wording only."""

import copy
import os
import time

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27018")
os.environ.setdefault("DB_NAME", "medios_test_unit")

import pytest  # noqa: E402

from app.api.routers.ecg import _tidy  # noqa: E402
from app.data import cardio_data  # noqa: E402
from app.services.ecg_leads import leads_in  # noqa: E402
from tests.unit.test_ecg_narrow import flags, reading  # noqa: E402

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("change", ["ST elevation", "ST depression", "T wave inversion", "Inverted"])
@pytest.mark.parametrize("between", [" ", " - ", "/ ", " / "])
def test_a_long_list_of_leads_is_read_at_once(change, between):
    """Each further lead once doubled the time: a list of 30 would have stopped the whole API for minutes."""
    started = time.perf_counter()
    flags("st_segments", f"{change} " + between.join(["V1", "V2", "V3", "V4", "V5", "V6"] * 3 + ["V1", "V2", "V3"]))
    assert time.perf_counter() - started < 1


@pytest.mark.parametrize("field", ["summary", "st_segments", "rapid_read"])
@pytest.mark.parametrize(
    "text",
    [
        # what follows without a comma does not take the change away
        "ST segments elevated V2-V4 QRS 90 ms.",
        "ST segments elevated V1-V3 Q waves present.",
        "ST segments elevated II III aVF rate 95.",
        "ST elevated anterior leads heart rate 110.",
        "ST segments elevated inferior leads P waves normal.",
        "T waves inverted V5-V6 LV strain.",
        "T waves inverted V1-V3 right ventricular strain.",
        "ST segments depressed V4-V6 LV strain pattern.",
        "ST segments depressed inferolateral leads baseline wander.",
        "Lead III ST segment raised by 2 mm.",
        # T-wave inversion in V1 or aVR is normal, but more leads are named
        "T wave inversion in V1 with tall R wave and in V2-V4 suggesting RV strain.",
        "T wave inversion in V1 with poor R wave progression and in V2-V3.",
        "T wave inversion in V1 with normal QRS, also in II, III and aVF.",
        "T wave inversion in V1, no ST deviation, and in V2-V3.",
        "T wave inversion in aVR with upright P waves, also in V5 and V6.",
        "T wave inversion in V1. Similar changes are seen in V2 and V3.",
        "T wave inversion in V1. Also V2 and V3.",
        "T wave inversion seen in V1; also in V2, V3.",
        "T wave inversion in V1; less pronounced in V2 and V3.",
        "Inverted T waves in V1 and neighbouring leads.",
        # ... or the inversion itself is called abnormal
        "T-wave inversion in V1 with a depth of 4 mm.",
        "T wave inversion in V1 (3 mm).",
        "Pathological T wave inversion in V1.",
        "Abnormal T wave inversion in V1 for this age.",
        "Dynamic T wave inversion in V1.",
        "T wave inversion in V1, not present on the previous ECG.",
        "T wave inversion in V1 suspicious for PE.",
        "T wave inversion in V1 raising concern for right heart strain.",
        "T wave inversion in V1 which was upright on the prior tracing.",
        "T wave inversion in V1, a change from the previous ECG.",
        "T wave inversion in V1 which may be ischemic.",
        "T wave inversion in V1. V2-V3 similar.",
        # "No X, Y and Z present" can be read both ways
        "No ST elevation, ST depression and T wave inversion present.",
        "No STEMI, T wave inversion and ST depression noted.",
        "No STEMI, ischaemic ST depression and T wave inversion present.",
        "No ST elevation, ischemic ST depression, ischemic T wave inversion.",
        # absent on an earlier tracing says nothing about this one
        "Initially ST elevation in V2-V4 was absent, then 3 mm.",
        "On arrival ST elevation in V2-V4 was absent, 3 mm at one hour.",
        "On admission ST elevation in the anterior leads was absent, but has developed.",
        "At 08:00 ST elevation in V2-V4 was absent, at 10:00 it is 3 mm.",
        "On the first ECG ST elevation in V2-V4 was absent, on the second it is present.",
        "Initial tracing: ST elevation in II, III, aVF was not present, repeat tracing shows 2 mm.",
        "ST elevation in II, III, aVF was absent, it has developed within the hour.",
        "On the previous ECG ST elevation and pathological Q waves were not seen.",
        "On the prior tracing ST elevation and pathological Q waves were not seen, both are present here.",
        "On the prior tracing ST elevation and pauses were not present.",
        "Previously ST depression and abnormal T waves were not present.",
        # not seen in one place, but in another
        "ST elevation is not seen in the limb leads and is marked in V2-V4.",
        "ST elevation is absent inferiorly and prominent anteriorly.",
        "Not able to exclude ST elevation in V3 due to artefact.",
        "Checked V1-V4 for ST elevation: V2 3 mm.",
        "Checked for ST elevation: inferior none, anterior 2 mm.",
        "Looked for ST elevation and found 2 mm in V2.",
        "ST elevation >=1 mm in V2 and V3, not seen in V5.",
    ],
)
def test_a_change_that_is_stated_is_flagged(field, text):
    assert flags(field, text), text


@pytest.mark.parametrize("field", ["summary", "rapid_read", "observations"])
@pytest.mark.parametrize(
    "text",
    [
        "Checked V1-V4 for ST elevation: isoelectric.",
        "Checked for reciprocal ST depression in I and aVL: isoelectric.",
        "Contiguous territories checked for ST elevation: inferior none, lateral none, anterior none.",
        "Looked for inferior ST elevation and found none.",
        "ECG criteria for STEMI (>=1 mm in >=2 contiguous leads) not met.",
        "ST elevation >=1 mm in 2 contiguous leads not seen.",
        "T waves in V1 inverted, all other leads upright.",
        "T waves in aVR inverted, normal.",
        "T waves upright in all leads except aVR and V1 where they are inverted.",
        "T waves are upright apart from aVR, where inversion is expected.",
        "T waves normal in amplitude and polarity, none inverted.",
        "V1-V6: ST isoelectric, T upright (inverted in V1).",
        "T wave inversion in aVR, upright in I, II and in V3-V6.",
        "T wave inversion in V1. Also upright P waves in II.",
        "No ST elevation, ST depression or T wave inversion present.",
        "No ST elevation, ST depression, T wave inversion seen.",
        "T wave inversion in V1, unchanged from the previous ECG.",
        "T wave inversion in V1, not ischemic.",
        "T wave inversion in V1. V2-V6 upright as well.",
        "Baseline depressed in V4 by wander.",
        "ST elevation in V2-V4 was not seen.",
        "ST elevation and pauses were not seen.",
        "Not able to see any ST elevation.",
    ],
)
def test_what_is_looked_for_and_not_found_stays_quiet(field, text):
    assert flags(field, [text] if field == "observations" else text) == []


@pytest.mark.parametrize(
    "text", ["T waves in V1 inverted, all other leads upright.", "T waves in aVR inverted, normal."]
)
def test_a_normal_inversion_stays_quiet_in_its_own_field(text):
    assert flags("t_waves", text) == []


@pytest.mark.parametrize(
    "value, leads",
    [
        ({"leads": ["V2", "V3"], "reciprocal": "none"}, ["V2", "V3"]),
        ({"leads": ["V2", "V3"], "territory": "none", "comment": "no"}, ["V2", "V3"]),
        ({"leads": ["V2", "V3"], "mm": 0}, []),
        ({"leads": ["V2", "V3"], "elevation": "none", "reciprocal": "none"}, []),
        ("V2, V3 all other leads normal", ["V2", "V3"]),
        ("V2, V3 and all the remaining leads isoelectric", ["V2", "V3"]),
        ("II, III, aVF, others normal", ["II", "III", "aVF"]),
        ("II, III, aVF: none", []),
        ("V1, V2, V3 all normal", []),
    ],
)
def test_the_leads_stay_when_only_something_else_is_absent(value, leads):
    assert leads_in(value) == leads


@pytest.mark.parametrize(
    "text",
    [
        "PR and QT intervals are prolonged.",
        "QT interval remains prolonged.",
        "QT interval may be prolonged.",
        "QT interval (corrected) is prolonged.",
        "QT (480 ms) is prolonged.",
        "QT/QTc 420/465 ms, prolonged.",
        "QTc shows prolongation.",
        "QT interval is significantly and markedly prolonged.",
        "QTc approx. 500 ms.",
        "QTc 0.5 s.",
        "QTc 460-500 ms.",
    ],
)
def test_a_long_qt_is_asked_about(text):
    assert "Prolonged QT" in suggestions(text)


@pytest.mark.parametrize(
    "text",
    [
        "QTc 410 ms, not prolonged.",
        "QTc 410 ms, prolonged PR interval.",
        "QT normal, PR prolonged.",
        "QTc 400-440 ms.",
        "QT interval is without prolongation.",
        "QTc 420 ms (prolonged if above 470).",
        "QT interval is neither short nor prolonged.",
        "Normal QTc. Prolonged PR interval.",
    ],
)
def test_a_normal_qt_is_not_asked_about(text):
    assert "Prolonged QT" not in suggestions(text)


def suggestions(text: str) -> list[str]:
    ecg = _tidy(copy.deepcopy(reading("rapid_read", text)))
    return [found["finding"] for found in cardio_data.suggested_history_from_ecg(ecg)]
