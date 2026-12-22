"""Identifiers never reach the AI provider, and findings are never lost to a careless match (ADR-030)."""

import time

import pytest

from app.clinical.phi_guard import scan_text
from app.clinical.redact import REMOVED, redact, redact_all

pytestmark = pytest.mark.unit

PATIENT = {
    "first_name": "Synthia",
    "middle_name": "Q",
    "last_name": "Testcase-Verma",
    "mrn": "MRN000123",
    "patient_number": "P00042",
    "phone": "+91 98765 43210",
    "email": "synthia.t@example.test",
    "address": "12 Lotus Lane, Kothrud, Pune 411038",
    "date_of_birth": "1974-05-03",
    "emergency_contact": "Husband 080 2345 678",
    "age": 52,
    "sex": "Female",
}


def named(first: str, last: str, **extra) -> dict:
    return {"first_name": first, "last_name": last, **extra}


@pytest.mark.parametrize(
    "text",
    [
        "Synthia has chest pain",
        "SYNTHIA's son says",
        "seen with synthia testcase-verma today",
        "Mrs. Verma, 52",
        "record MRN000123",
        "UHID: 99812-A",
        "no. P00042",
        "call 98765 43210 at night",
        "call 9876543210",
        "call +91-98765-43210",
        "call (98765) 43210",
        "mail synthia.t@example.test",
        "other mail someone.else@example.test",
        "lives at 12 Lotus Lane, Kothrud, Pune",
        "lives at 12 lotus  lane",
        "from Kothrud",
        "PIN 411038",
        "PIN 411 038",
        "DOB: 03/05/1974",
        "D.O.B. 3 May 1974",
        "born on 3rd May 1974",
        "birth date 1974-05-03",
        "Aadhaar 1234 5678 9012",
        "Husband 080 2345 678",
        "Patient name: Synthi Verm",
        "patient name - raju",
        "Vermaji feels weak",
        "seen with Synthia Testcase-Vermaji",
        "3/5/1974 as told by the son",
        "03-05-74 on the old card",
        "3rd May 1974 on the old card",
        "UHID No. 99812",
        "OPD No: 99812/26",
        "ABHA 91-1234-5678-2345",
        "ABHA 91123456782345",
        "synthi.verm@abdm",
        "PAN ABCDE5678F",
        "Aadhaar 2345 6789 0123 / PAN ABCDE5678F",
        "Aadhaar no. 2345 6789 0123/mobile given",
        "platelet donor 9812 345 678",
        "urine lab phone 0141 234 5678",
        "wife 9812 345 678 / husband",
        "UHID 2019-12-23-0045",
        "IP No 12-05-2023-0045",
        "UHID 23-12-2019-445",
        "May 3, 1974 on the old card",
        "May 3 1974 on the old card",
        "3-May-74 on the old card",
        "3rd of May 1974 on the old card",
        "1974/05/03 on the old card",
    ],
)
def test_identifiers_are_removed(text):
    out = redact(text, PATIENT)
    assert REMOVED in out
    low = out.lower()
    for secret in (
        "6789",
        "0123",
        "9812",
        "0141",
        "synthia",
        "testcase",
        "verma",
        "000123",
        "99812",
        "00042",
        "98765",
        "43210",
        "@",
        "lotus",
        "raju",
    ):
        assert secret not in low
    for secret in ("kothrud", "pune", "411", "1974", "5678", "2345", "synthi", "verm", "0045", "445"):
        assert secret not in low
    assert scan_text(out) == []


@pytest.mark.parametrize(
    "text",
    [
        "BP 120/80 mmHg, HR 72 bpm, SpO2 98%, temp 37.2 °C",
        "BP 120 80, HR 72, RR 18, SpO2 98",
        "120 80 72 18 98 37",  # a row of vitals has as many digits as a phone number
        "Metformin 1000-500-1000 mg",
        "platelets 45000 52000 80000",
        "Tab paracetamol 650 mg 1-0-1 x 5 days",
        "insulin glargine 14 units at 22:00",
        "2026-12-01 28 day cycle",
        "G2P1, LMP 12/10/2026, EDD 19/07/2027",
        "LMP 20-12-2026 14 weeks",
        "Drug-eluting stent 04.11.2026",
        "Urine output 1450 1320 1500 ml",
        "TLC 11200 12350 10480",
        "platelets 45210 52340",
        "platelet count: 45210 52340 / cumm",
        "Urine output 2450 1320 1500 ml",
        "TLC was 11210 12350/uL",
        "BP in contact with TB ward 120 80 72 18 98",
        "admitted to hospital no fever",
        "vitamin B12, HbA1c 7.2, T12 fracture, L4-L5 disc",
        "Pt: denies chest pain",  # deleting "denies" would invert the finding
        "Patient - vomiting since morning",
        "taken to hospital no relief",
        "born on time by normal delivery",
        "Right facial droop. Power 3/5 in the right arm.",
    ],
)
def test_clinical_text_is_untouched(text):
    assert redact(text, PATIENT) == text


@pytest.mark.parametrize(
    ("patient", "text"),
    [
        (named("Ram", "Das"), "program, dashboard, gram stain, Ramipril 5 mg"),
        (named("Asha", "Sen"), "sensation reduced, sent home, absent reflexes"),
        (named("Om", "Li"), "vomiting, li, om"),  # one and two letter names identify nobody
        (named("Mr", "-"), "Mr has - pain"),
        (named("", ""), "chest pain"),
        ({}, "chest pain"),
    ],
)
def test_only_whole_names_match(patient, text):
    assert redact(text, patient) == text


@pytest.mark.parametrize(
    ("patient", "text", "expected"),
    [
        (named("Rahul", "Stone"), "Kidney stone, 6 mm. Stone passed.", "Kidney stone, 6 mm. Stone passed."),
        (named("Rahul", "Stone"), "Rahul Stone has a kidney stone", "[removed] has a kidney stone"),
        (named("Rahul", "Stone"), "Rahul K. Stone has a kidney stone", "[removed] has a kidney stone"),
        (named("Rahul", "Stone"), "STONE RAHUL: renal STONE", "[removed]: renal STONE"),
        (named("Rahul", "Stone"), "Mr Stone reports a stone", "[removed] reports a stone"),
        (named("Rahul", "Pain"), "Chest pain\nPain since morning", "Chest pain\nPain since morning"),
        (named("Gagan", "Deep"), "deep vein thrombosis; Gagan Deep walks", "deep vein thrombosis; [removed] walks"),
        (named("Ana", "Bell"), "ANA positive. Bell's palsy.", "ANA positive. Bell's palsy."),
        (named("Unknown", "Male"), "Unknown or not assessed: fever. Male.", "Unknown or not assessed: fever. Male."),
        (named("Baby of Sunita", ""), "Baby feeding well. Sunita anaemic.", "Baby feeding well. [removed] anaemic."),
    ],
)
def test_a_name_that_is_also_a_clinical_word(patient, text, expected):
    assert redact(text, patient) == expected


def test_a_phone_number_after_a_date_goes_and_the_date_stays():
    assert redact("LMP 20-12-2026 91234 56789", PATIENT) == "LMP 20-12-2026 [removed]"


def test_a_house_number_is_not_a_vitamin():
    p = named("Rahul", "Verma", address="B-12, Green Park, Block C, New Delhi 110016")
    text = "Vitamin B-12 deficiency on treatment, B-12 420 pg/ml, heart block C"
    assert redact(text, p) == text
    assert redact("lives at B-12, Green Park, Block C, New Delhi", p).count("Green") == 0


def test_every_text_of_a_record_is_redacted_on_its_own():
    """As JSON a line break is the letters backslash and n, which would hide the start of the next word."""
    facts = {
        "notes": ["Fever\nSynthia was seen\nMRN: 55512\nDOB: 03/05/1974", {"value": "a\tVerma"}],
        "n": 3,
        "x": None,
    }
    out = redact_all(facts, PATIENT)
    assert out == {
        "notes": [f"Fever\n{REMOVED} was seen\n{REMOVED}\n{REMOVED}", {"value": f"a\t{REMOVED}"}],
        "n": 3,
        "x": None,
    }


def test_a_short_record_number_of_digits_only():
    p = named("Rahul", "Verma", mrn="48213")
    assert redact("UHID No. 48213, file 48213. TLC 48200.", p) == "UHID No. [removed], file [removed]. TLC 48200."


def test_record_numbers_that_look_like_findings():
    odd = named("Rahul", "Verma", mrn="NIL", patient_number="120", phone="n/a")
    assert redact("Allergies nil. BP 120/80.", odd) == "Allergies nil. BP 120/80."
    assert redact("MRN 120", odd) == REMOVED  # still removed when it is labelled


def test_names_in_other_scripts():
    p = named("सीता", "शर्मा")
    assert redact("सीता को दर्द है।", p) == "[removed] को दर्द है।"
    assert redact("शर्मा।", p) == "[removed]।"
    assert redact("Jose\u0301 fell", named("Jos\u00e9", "Rao")) == "[removed] fell"  # composed and decomposed forms


@pytest.mark.parametrize("text", ["a" * 20_000, "MRN" + " " * 20_000, "born on" + "\n" * 20_000, "+1-" * 7_000])
def test_hostile_text_does_not_hang_the_server(text):
    started = time.perf_counter()
    redact(text, PATIENT)
    assert time.perf_counter() - started < 1


def test_without_a_patient_the_general_patterns_still_apply():
    assert redact("call 9876543210 now", None) == "call [removed] now"
    assert redact("Chest pain for 3 days", None) == "Chest pain for 3 days"
