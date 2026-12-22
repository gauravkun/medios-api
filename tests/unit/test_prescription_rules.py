"""Hermetic unit tests: medicine input, the same-medicine rule and what completing an encounter needs (ADR-029)."""

import pytest
from pydantic import ValidationError

from app.clinical import prescription as rx

pytestmark = pytest.mark.unit


def test_text_is_trimmed_and_blank_becomes_null():
    m = rx.MedicineIn(
        generic_name="  Metformin\n 2. Other ", strength=" ", frequency="twice  daily ", instructions=" After food\n"
    )
    assert m.generic_name == "Metformin 2. Other"  # one line, so a name cannot forge a second line on the printout
    assert (m.strength, m.frequency, m.instructions) == (None, "twice daily", "After food")


def test_times_of_day_are_unique_and_in_day_order():
    assert rx.MedicineIn(generic_name="A", time_of_day=["night", "morning", "night"]).time_of_day == [
        "morning",
        "night",
    ]


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"generic_name": "   "},
        {"generic_name": "x" * 201},
        {"generic_name": "A", "strength": 0},
        {"generic_name": "A", "strength": "x" * 201},
        {"generic_name": "A", "instructions": "x" * 1001},
        {"generic_name": "A", "time_of_day": ["noon"]},
        {"generic_name": "A", "source": "ai"},
        {"generic_name": "A", "owner_id": "someone-else"},
    ],
)
def test_bad_medicine_is_rejected(bad):
    with pytest.raises(ValidationError):
        rx.MedicineIn(**bad)


def med(name="Metformin", strength="500 mg", frequency="Twice daily", **extra):
    return {"generic_name": name, "strength": strength, "frequency": frequency, **extra}


def test_same_medicine_ignores_case_and_spaces_only():
    assert rx.identity(med()) == rx.identity(med("METFORMIN ", "500mg", "twice  daily"))
    assert rx.identity(med(strength=None)) == rx.identity(med(strength=""))
    assert rx.identity(med()) != rx.identity(med(strength="850 mg"))
    assert rx.identity(med()) != rx.identity(med(frequency="Once daily"))
    assert rx.identity(med("Telma 40", None)) != rx.identity(med("Telma", "40"))
    assert rx.identity(med(None, brand_name="Glycomet")) == rx.identity(med("Glycomet"))


def test_an_active_medicine_outweighs_the_no_medicines_mark():
    enc = {"patient_id": "p", "prescription": {"no_medicines": True}}
    assert rx.plan_of(enc, []) == {"no_medicines": True, "general_instructions": []}
    assert rx.plan_of(enc, [med()])["no_medicines"] is False


def test_what_completing_needs():
    done = {"no_medicines": True}
    assert rx.missing({"patient_id": "p", "prescription": done}, []) is None
    assert rx.missing({"patient_id": "p"}, [med()]) is None
    assert "Add the prescription first" in (rx.missing({"patient_id": "p"}, []) or "")
    assert "Link a patient" in (rx.missing({"patient_id": None, "prescription": done}, []) or "")
