"""Text of the change log: no recorded value may be missing from it (ADR-027)."""

import pytest

from app.clinical.addenda_log import diff_snapshots, neuro_text, pulse_text

pytestmark = pytest.mark.unit


def test_pulse_values_show_even_when_the_note_was_edited():
    before = {"data": {"pulse_rate": 72, "sbp": 118, "dbp": 76}, "note_text": "Regular pulse", "generated_note": "g"}
    after = {**before, "data": {"pulse_rate": 128, "sbp": 210, "dbp": 120, "femoral_volume": "Absent"}}
    assert pulse_text(before) != pulse_text(after)
    text = pulse_text(after) or ""
    for line in ("Pulse rate: 128 /min", "Systolic BP (Korotkoff phase I): 210 mmHg", "Femoral pulse volume: Absent"):
        assert line in text.split("\n")
    assert text.endswith("Note: Regular pulse") and pulse_text(None) is None and pulse_text({"data": {}}) is None


def test_neurology_names_the_steps_and_the_logics():
    rec = {"case_text": "Tremor", "exam_done": ["Plantar reflex"], "manual_logics": {"dementia_subtype": True}}
    text = neuro_text(rec) or ""
    assert "Examination steps done: Plantar reflex" in text
    assert "Diagnostic logics set by the doctor: Dementia subtype on" in text
    assert neuro_text({**rec, "exam_done": ["Fundoscopy"]}) != text


def test_a_linked_patient_is_a_change():
    linked = diff_snapshots({"encounter": {"patient_id": None}}, {"encounter": {"patient_id": "p1"}})
    assert [(c["label"], c["action"], c["to"]) for c in linked] == [("Patient", "added", "p1")]
    assert diff_snapshots({"encounter": {}}, {"encounter": {"patient_id": "p1"}}) == []  # an older snapshot
