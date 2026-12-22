"""Text built for hub documents: exact prescription lines, and facts that never say more than was recorded."""

import os

import pytest

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.clinical import hub_documents as docs  # noqa: E402
from app.clinical.neuro import SUPPORT_NOTE  # noqa: E402

pytestmark = pytest.mark.unit

EMPTY = {
    "neurology": None,
    "pulse_bp_note": None,
    "presenting_complaint": "Chest pain",
    "free_text_complaints": [],
    "setting": "OPD",
    "context": None,
    "complaints": [],
    **{key: [] for key in docs.HISTORY_SECTIONS},
    "vitals_latest": [],
    "vitals_not_recorded": ["bp"],
    "history_domains_not_recorded": ["allergies"],
    "examination_findings": [],
}
PATIENT = {"first_name": "Synthia", "age": 52, "sex": "Female"}
SUPPORT = {
    "engine_version": "2.1",
    "localisation": {
        "levels": [{"level": "cerebrum", "prob": 0.7}],
        "sub": None,
        "low_confidence": True,
        "supporting": [],
    },
    "logics": [],
    "next_tests": [{"source": "cerebrum", "tests": ["CT head"]}],
}


def med(name, **extra):
    return {"generic_name": name, "time_of_day": [], **extra}


def test_prescription_text_lists_every_printed_field():
    items = [
        med(
            "Paracetamol",
            strength="650 mg",
            frequency="Twice a day",
            duration="5 days",
            time_of_day=["morning", "night"],
            instructions="After food\nwith water",
        ),
        med("Calcium", strength=None),
    ]
    plan = {"general_instructions": [{"text": "Walk 30 minutes"}, {"text": " Drink  water "}]}
    assert docs.prescription_text(items, plan).split("\n") == [
        "1. Paracetamol 650 mg",
        "   Frequency: Twice a day",
        "   Duration: 5 days",
        "   Time of day: Morning, Night",
        "   How to take: After food with water",
        "2. Calcium",
        "",
        "General instructions",
        "- Walk 30 minutes",
        "- Drink water",
    ]


def test_no_medicines_is_only_claimed_once_it_is_decided():
    walk = {"general_instructions": [{"text": "Walk"}]}
    assert docs.prescription_text([], {}) == "No medicines prescribed."
    assert docs.prescription_text([], walk) == "No medicines prescribed.\n\nGeneral instructions\n- Walk"
    assert docs.prescription_text([], {}, undecided=True) == ""
    assert docs.prescription_text([], walk, undecided=True) == "General instructions\n- Walk"


def test_nothing_recorded_gives_no_facts():
    assert docs.facts_text(EMPTY, PATIENT, []) == ""


def test_facts_keep_no_unknown_and_unasked_apart():
    complaint = {
        "complaint": "Chest pain",
        "relevant_positives": [
            {"question": "Duration", "value": {"amount": 1, "unit": "days"}, "notes": None},
            {"question": "Sweating", "value": None, "notes": "at night"},
        ],
        "relevant_negatives": [{"question": "Syncope", "notes": None}],
        "unknown_or_unassessed": [{"question": "Orthopnoea", "state": "not_assessed", "notes": None}],
        "no_response": [{"question": "Palpitations", "required": True}],
    }
    st = {
        **EMPTY,
        "complaints": [complaint],
        "allergy_history": [{"state": "negative", "text": None, "source": "encounter_confirmed"}],
        "family_history": [{"state": "unknown", "text": None, "source": "encounter_confirmed"}],
        "vitals_latest": [{"name": "bp", "value": 150.0, "value_2": 95.0, "unit": "mmHg"}],
        "examination_findings": [{"system": "general", "text": "Pallor"}],
    }
    text = docs.facts_text(st, PATIENT, [])
    for line in (
        "Patient: 52 years, Female",
        "Presenting complaints: Chest pain",
        "- Duration: 1 day",
        "- Sweating: Yes (note: at night)",
        "- Syncope: No",
        "- Orthopnoea: not assessed",
        "Allergies:\n- absent",
        "Family history:\n- unknown",
        "- Blood pressure: 150/95 mmHg",
        "- General: Pallor",
    ):
        assert line in text, line
    assert "Palpitations" not in text  # never asked: the model must not see it, so it cannot deny it
    assert "Synthia" not in text


def test_neurology_findings_are_facts_but_engine_results_are_not():
    neurology = {"findings": "Right facial droop.", "support": SUPPORT, "support_note": SUPPORT_NOTE}
    st = {**EMPTY, "neurology": neurology}
    text = docs.facts_text(st, PATIENT, [])
    assert "Neurology findings:\n- Right facial droop." in text
    assert not any(x in text for x in ("Cerebrum", "cerebrum", "70", "CT head", "engine"))
    tail = docs.exact_sections(st, "1. Aspirin 75 mg")
    recorded = "Neurology findings (as recorded)\nRight facial droop."  # word for word, whatever the model wrote
    assert tail.startswith(f"\n\nPrescription\n1. Aspirin 75 mg\n\n{recorded}\n\n{docs.NEURO_HEADING}\n")
    assert "Localisation (low confidence): Cerebrum 70%" in tail and "CT head" in tail


def test_exact_sections_appear_only_when_there_is_something_to_print():
    assert docs.exact_sections(EMPTY, "") == ""
    only_findings = {**EMPTY, "neurology": {"findings": "x", "support": None}}
    assert docs.exact_sections(only_findings, "") == "\n\nNeurology findings (as recorded)\nx"


def test_the_exact_part_follows_the_encounter():
    old, new = "\n\nPrescription\n1. A 10 mg", "\n\nPrescription\n1. A 5 mg"
    assert docs.replace_exact("Story." + old, old, new) == "Story." + new
    assert docs.replace_exact("Edited story." + old + "\nBye", old, new) == "Edited story." + new + "\nBye"
    assert docs.replace_exact("Story.", "", new) == "Story." + new  # nothing was prescribed yet
    assert docs.replace_exact("Story." + old, old, "") == "Story."
    edited = docs.replace_exact("Story.\n\nPrescription\n1. A 10mg", old, new)
    assert edited == f"Story.\n\nPrescription\n1. A 10mg\n\n{docs.REPLACED_HEADING}{new}"


def test_missing_age_and_sex_are_said_to_be_missing():
    st = {**EMPTY, "context": "Seen at camp"}
    assert "Patient: age not recorded, sex not recorded" in docs.facts_text(st, {}, [])
