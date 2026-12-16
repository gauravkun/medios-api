"""Hermetic unit tests: the PATCH /encounters body accepts only typed, capped, whitelisted fields."""

import pytest
from pydantic import ValidationError

from app.schemas.encounter_update import EncounterUpdate

pytestmark = pytest.mark.unit


def test_only_sent_fields_are_returned():
    body = EncounterUpdate(vitals={"pulse": 96}, plan="rest")
    assert body.changes() == {"vitals": {"pulse": 96}, "plan": "rest"}


def test_unknown_and_privileged_fields_are_dropped():
    body = EncounterUpdate.model_validate(
        {"plan": "x", "owner_id": "attacker", "patient_id": "p9", "id": "e9", "deleted_at": None, "$set": {"a": 1}}
    )
    assert body.changes() == {"plan": "x"}


def test_explicit_null_is_kept_like_before():
    assert EncounterUpdate(assessment=None).changes() == {"assessment": None}


@pytest.mark.parametrize(
    "payload",
    [
        {"history": ["not", "a", "dict"]},
        {"complaints": {"not": "a list"}},
        {"vitals": "string"},
        {"plan": 123},
        {"plan": "x" * 50_001},
        {"status": "s" * 33},
    ],
)
def test_wrong_types_and_oversize_values_are_rejected(payload):
    with pytest.raises(ValidationError):
        EncounterUpdate.model_validate(payload)


def test_existing_client_payload_shapes_still_validate():
    body = EncounterUpdate.model_validate(
        {
            "complaints": [{"id": "fever", "answers": {"duration": "3 days", "severity": 7}}],
            "vitals": {"temperature": "102 F", "pulse": 96},
            "history": {"smoking": "Never", "past_medical": ["Hypertension"]},
            "specialty": {"gestational_age": "32 weeks", "gravida": 2},
        }
    )
    assert set(body.changes()) == {"complaints", "vitals", "history", "specialty"}
