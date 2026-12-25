"""Hermetic unit tests (no Mongo, no server): PHI guard pattern and structure checks."""

import pytest

from app.clinical import phi_guard, pulse_bp

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "text,kind",
    [
        ("SSN 123-45-6789 on file", "us_ssn"),
        ("MRN: AB12345", "mrn"),
        ("DOB 01/02/1980", "dob"),
        ("seen on 12/03/2021", "full_date"),
        ("Patient: Ramesh", "patient_label"),
    ],
)
def test_scan_text_flags_identifiers(text, kind):
    assert kind in {h["type"] for h in phi_guard.scan_text(text)}


def test_scan_text_clean_clinical_text_has_no_hits():
    assert phi_guard.scan_text("Beta blockers reduce mortality after myocardial infarction.") == []


def test_scan_text_empty_is_safe():
    assert phi_guard.scan_text("") == []
    assert phi_guard.scan_text(None) == []  # type: ignore[arg-type]


def test_known_patient_name_is_flagged_on_word_boundary_only():
    assert phi_guard.scan_text("review of Sharma case", known_identifiers=["sharma"])
    assert phi_guard.scan_text("sharmaine is unrelated", known_identifiers=["sharma"]) == []


def test_short_identifiers_are_ignored_to_avoid_false_positives():
    assert phi_guard.scan_text("the cat sat", known_identifiers=["cat"]) == []


def test_assert_no_phi_raises_with_hit_types():
    with pytest.raises(phi_guard.PHIViolation) as ei:
        phi_guard.assert_no_phi({"title": "t", "body": "MRN: ZZ9999"})
    assert "mrn" in str(ei.value)


def test_structural_forbidden_keys_are_rejected():
    with pytest.raises(phi_guard.PHIViolation):
        phi_guard.assert_no_phi({"title": "t", "patient_id": "p1"})


def test_flag_helpers_return_status_and_text():
    for fn, val in [(pulse_bp.rate_flag, 72), (pulse_bp.sbp_flag, 120), (pulse_bp.dbp_flag, 80)]:
        out = fn(val)
        assert isinstance(out, dict) and out.keys() >= {"status", "text"}
