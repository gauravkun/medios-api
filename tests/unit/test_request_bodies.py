"""Hermetic unit tests: legacy request bodies reject unknown fields and enforce size caps."""

import pytest
from pydantic import ValidationError

from app.schemas import request_bodies as rb

pytestmark = pytest.mark.unit

VALID = {
    rb.GoogleSignInBody: {"id_token": "x" * 40},
    rb.ProfileBody: {"name": "Dr A"},
    rb.EcgAnalyzeBody: {"attachment_id": "a", "patient_id": "p"},
    rb.EcgReviewBody: {"clinician_interpretation": "ok", "review_status": "CLINICIAN_CONFIRMED"},
    rb.EcgStructuredBody: {"rate_bpm": 72},
    rb.FavouriteBody: {"complaint_id": "c"},
    rb.FavouriteOrderBody: {"complaint_ids": ["a", "b"]},
    rb.CustomComplaintBody: {"display_name": "Cough"},
    rb.PatientBody: {"first_name": "Asha"},
    rb.PatientUpdate: {"phone": "000"},
    rb.EncounterBody: {"patient_id": "p"},
    rb.GenerateBody: {"encounter_id": "e", "doc_type": "hopi"},
    rb.DocEditBody: {"content": "text"},
    rb.ExtractBody: {"attachment_id": "a"},
    rb.ConfirmMedsBody: {"patient_id": "p", "medications": [{"generic_name": "x"}]},
}


@pytest.mark.parametrize("model", list(VALID))
def test_valid_body_is_accepted(model):
    model(**VALID[model])


@pytest.mark.parametrize("model", list(VALID))
def test_unknown_field_is_rejected(model):
    with pytest.raises(ValidationError):
        model(**VALID[model], owner_id="someone-else")


@pytest.mark.parametrize(
    "model,field,value",
    [
        (rb.GoogleSignInBody, "id_token", "x" * 4097),
        (rb.GoogleSignInBody, "id_token", "x" * 19),
        (rb.ProfileBody, "name", "x" * 201),
        (rb.EcgReviewBody, "clinician_interpretation", "x" * 50_001),
        (rb.EcgReviewBody, "review_status", "CLINICIAN_APPROVED_BY_ME"),
        (rb.EcgStructuredBody, "rate_bpm", 9999),
        (rb.EcgStructuredBody, "qtc_ms", -1),
        (rb.EcgStructuredBody, "st_grid", {f"L{i}": "STE" for i in range(13)}),
        (rb.FavouriteOrderBody, "complaint_ids", ["a"] * 501),
        (rb.CustomComplaintBody, "display_name", ""),
        (rb.PatientBody, "first_name", ""),
        (rb.PatientUpdate, "first_name", ""),
        (rb.PatientUpdate, "age", 200),
        (rb.PatientBody, "first_name", "x" * 101),
        (rb.PatientBody, "age", 200),
        (rb.PatientBody, "allergies", ["x"] * 51),
        (rb.PatientBody, "allergies", ["x" * 201]),
        (rb.PatientBody, "weight", 5000),
        (rb.DocEditBody, "content", "x" * 50_001),
        (rb.ConfirmMedsBody, "medications", [{"generic_name": "x"}] * 51),
        (rb.ConfirmMedsBody, "medications", [{"generic_name": "x" * 201}]),
    ],
)
def test_oversized_or_out_of_range_values_are_rejected(model, field, value):
    with pytest.raises(ValidationError):
        model(**{**VALID[model], field: value})


def test_review_status_accepts_each_documented_value():
    for status in ("CLINICIAN_CONFIRMED", "CLINICIAN_EDITED", "CLINICIAN_REJECTED"):
        rb.EcgReviewBody(clinician_interpretation="x", review_status=status)


def test_medication_extra_keys_are_ignored_not_stored():
    body = rb.ConfirmMedsBody(patient_id="p", medications=[{"generic_name": "x", "owner_id": "evil", "_id": 1}])
    assert not hasattr(body.medications[0], "owner_id")
    assert body.medications[0].generic_name == "x"


def test_patient_update_accepts_a_partial_body_but_create_still_needs_a_first_name():
    assert rb.PatientUpdate(phone="000").changes() == {"phone": "000"}
    assert rb.PatientUpdate().changes() == {}
    with pytest.raises(ValidationError):
        rb.PatientBody(phone="000")


def test_patient_update_changes_keeps_only_sent_fields_and_null_clears():
    body = rb.PatientUpdate(phone="", email=None, age=None, allergies=["penicillin"])
    assert body.changes() == {"phone": "", "email": None, "age": None, "allergies": ["penicillin"]}


def test_patient_update_cannot_clear_the_first_name():
    with pytest.raises(ValidationError):
        rb.PatientUpdate(first_name=None)
