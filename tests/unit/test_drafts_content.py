"""What counts as content when an unfinished encounter is removed (ADR-031). Pure logic, no database."""

from __future__ import annotations

import pytest

from app.clinical import drafts

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "blank", [None, "", "  \n", {}, [], {"bp": "", "hr": None}, {"answers": {}, "presentation": None}]
)
def test_nothing_entered(blank):
    assert drafts.filled(blank) is False


@pytest.mark.parametrize(
    "entered", ["x", 0, False, ["", "x"], {"answers": {"smoker": False}}, {"a": [{"b": {"c": 0}}]}]
)
def test_answers_count_even_when_they_are_no_or_zero(entered):
    assert drafts.filled(entered) is True


def test_every_section_of_the_form_is_checked_before_an_encounter_is_erased():
    assert {
        "checklist_responses",
        "encounter_vitals",
        "encounter_findings",
        "encounter_observations",  # pulse and BP, neurology
        "encounter_history_entries",
        "history_summaries",
        "encounter_prescription_items",
        "lab_reports",
    } <= set(drafts.ENTRY_COLLECTIONS)
    assert set(drafts.WORKUP_FIELDS) == {
        "complaints",
        "history",
        "vitals",
        "examination",
        "specialty",
        "cardio",
        "investigations",
        "assessment",
        "plan",
    }
