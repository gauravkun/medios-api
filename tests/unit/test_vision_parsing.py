"""What the model returns is untrusted: medicines, lab reports and ECG readings are checked before anyone sees them."""

from __future__ import annotations

import json
import os
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("DB_NAME", "medios_unit_test")

from app.api.routers.ecg import _tidy  # noqa: E402
from app.api.routers.medications import parse_medicines  # noqa: E402
from app.clinical import lab_reports as L  # noqa: E402
from app.data import cardio_data  # noqa: E402
from app.schemas.request_bodies import ConfirmMedsBody  # noqa: E402

pytestmark = pytest.mark.unit


# --- prescriptions -------------------------------------------------------------------------------------------
def meds(*items) -> tuple[list[dict], int]:
    parsed = parse_medicines(json.dumps({"medications": list(items)}))
    assert parsed is not None
    return parsed


def test_medicines_keep_what_is_written_and_null_the_rest():
    found, unread = meds(
        {"generic_name": None, "brand_name": " Dolo ", "strength": 650, "frequency": "1-0-1", "duration": ""}
    )
    assert unread == 0
    assert found == [
        {
            "generic_name": None,
            "brand_name": "Dolo",
            "strength": "650",
            "route": None,
            "frequency": "1-0-1",
            "duration": None,
            "indication": None,
        }
    ]


def test_medicine_without_a_legible_name_is_counted_not_guessed():
    found, unread = meds(
        {"generic_name": None, "brand_name": None, "strength": "500 mg"},
        {"generic_name": "[illegible]", "strength": "5 mg"},
        {"generic_name": "Unknown", "brand_name": "n/a"},
        {"generic_name": "Metformin", "strength": "illegible"},
        {"generic_name": ["Aspirin", "Clopidogrel"]},
        {"generic_name": "x" * 201},
        "Atorvastatin 10 mg",
        None,
    )
    assert [(m["generic_name"], m["strength"]) for m in found] == [("Metformin", None)] and unread == 7


def test_model_cannot_set_server_fields_and_a_draft_can_be_confirmed():
    found, _ = meds({"generic_name": "Metformin", "source": "DOCTOR", "id": "x", "owner_id": "someone"})
    assert not {"source", "id", "owner_id"} & found[0].keys()
    ConfirmMedsBody.model_validate({"patient_id": "p", "medications": found})


def test_answers_that_are_not_a_medicine_list():
    assert parse_medicines('```json\n[{"generic_name": "Metformin"}]\n```') is not None  # a bare list is fine
    assert parse_medicines('{"medications": []}') == ([], 0)
    for raw in ("", "I cannot read this image.", "{}", '{"medications": "none"}', '{"medications": [{"generic_n'):
        assert parse_medicines(raw) is None, raw


def test_a_cut_off_list_is_not_taken_for_a_complete_one():
    assert parse_medicines('[{"generic_name": "Metformin"}, {"generic_name": "Ate') is None
    assert parse_medicines('{"medications": [{"generic_name": "Metformin"}, {"generic_name": "Ate') is None


# --- lab reports ---------------------------------------------------------------------------------------------
def page(results=(), **fields) -> L.PageRead:
    parsed = L.parse_page(json.dumps({"results": list(results), **fields}))
    assert parsed is not None
    return parsed


def test_results_are_kept_as_printed():
    read = page(
        [
            {"panel": "CBC", "name": "Haemoglobin", "value": "13.50", "unit": "g/dL", "reference_range": "13.0 - 17.0"},
            {"name": "TSH", "value": "<0.01", "flag": "L"},
            {"name": "Urine protein", "value": "Nil"},
            {"name": "Potassium", "value": None, "confidence": 0.2, "page": 7},
        ],
        title="Health check",
        report_date="2026-03-12",
    )
    assert read.unread == 0
    assert [(r["name"], r["value"], r["flag"]) for r in read.results] == [
        ("Haemoglobin", "13.50", None),
        ("TSH", "<0.01", "L"),
        ("Urine protein", "Nil", None),  # "nil" is a result, not a missing value
        ("Potassium", None, None),
    ]
    assert all(r["page"] is None for r in read.results)  # the page comes from us, not from the model


def test_out_of_range_value_without_a_printed_flag_stays_unflagged():
    read = page([{"name": "Potassium", "value": "7.9", "unit": "mmol/L", "reference_range": "3.5 - 5.1"}])
    assert read.results[0]["flag"] is None


@pytest.mark.parametrize(
    ("printed", "stored", "unread"),
    [
        ("H", "H", 0),
        ("Low", "L", 0),
        ("hh", "HH", 0),
        ("Critical", "abnormal", 0),
        ("Normal", None, 0),
        ("", None, 0),
        ("borderline?", None, 1),
        (["H"], None, 1),
    ],
)
def test_flags(printed, stored, unread):
    read = page([{"name": "Sodium", "value": "128", "flag": printed}])
    assert (read.results[0]["flag"], read.results[0]["value"], read.unread) == (stored, "128", unread)


def test_malformed_entries_are_counted_and_left_out():
    read = page(
        [
            {"name": None, "value": "5"},
            {"value": "5"},
            "text",
            None,
            {"name": "ALT", "value": {"a": 1}},
            {"name": "AST"},
        ]
    )
    assert [r["name"] for r in read.results] == ["AST"] and read.unread == 5


@pytest.mark.parametrize(
    "bad", ["12/03/2026", "2026-13-40", "0", 0, 1773273600, "1026-03-12", str(date.today() + timedelta(days=40))]
)
def test_unclear_dates_are_left_for_the_doctor(bad):
    read = page([], report_date=bad)
    assert read.fields["report_date"] is None and read.unread == 1


def test_answers_that_are_not_a_report():
    for raw in ("", "Sorry", "[]", "{}", '{"results": null}', '{"results": [{"name": "ALT", "value": "4'):
        assert L.parse_page(raw) is None, raw


def test_pages_are_merged_in_order_with_page_numbers():
    report, unread = L.merge(
        {
            2: page(
                [{"name": "TSH", "value": "2.1"}], lab_name="Other name", report_date="2026-03-12", notes="Fasting"
            ),
            1: page([{"name": "ALT", "value": "40"}, {"name": ""}], lab_name="Test Lab", notes="Haemolysed"),
        }
    )
    assert [(r["name"], r["page"]) for r in report["results"]] == [("ALT", 1), ("TSH", 2)] and unread == 1
    assert report["lab_name"] == "Test Lab" and report["report_date"] == "2026-03-12"
    assert report["notes"] == "Haemolysed\nFasting"
    L.LabReportIn.model_validate({**report, "patient_id": "p"})  # the draft can be sent back as it is


def test_two_reports_in_one_file_do_not_share_a_date():
    report, unread = L.merge({1: page([], report_date="2026-03-12"), 2: page([], report_date="2025-01-02")})
    assert report["report_date"] is None and unread == 1


def test_saved_report_limits():
    ok = {"patient_id": "p", "results": [{"name": "ALT"}]}
    L.LabReportIn.model_validate(ok)
    for bad in (
        {"results": []},
        {"results": [], "notes": "   "},
        {"results": [{"name": "ALT"}] * 501},
        {"results": [{"name": "ALT", "flag": "very high"}]},
        {"results": [{"name": "ALT", "diagnosis": "hepatitis"}]},
        {"results": [{"name": "ALT", "page": 0}]},
        {"report_date": "12/03/2026"},
        {"owner_id": "someone"},
        {"reader": {"provider": "other", "model": "m"}},
    ):
        with pytest.raises(ValidationError):
            L.LabReportIn.model_validate({**ok, **bad})


# --- ECG -----------------------------------------------------------------------------------------------------
def test_ecg_reading_with_wrong_types_neither_crashes_nor_loses_st_elevation():
    passes = [
        _tidy({"rhythm": "Sinus", "ischemia": None}),
        _tidy({"rhythm": "Sinus", "ischemia": {"st_elevation_leads": "V2, V3 and aVL"}, "urgent_flags": "Chest pain"}),
        _tidy({"rhythm": "Sinus", "ischemia": "ST elevation in V2"}),
    ]
    merged, consensus = cardio_data.merge_ecg_passes(passes)
    assert merged["ischemia"]["st_elevation_leads"] == ["aVL", "V2", "V3"] and consensus["disagreement"] is True
    assert passes[1]["urgent_flags"] == ["Chest pain"]
    assert cardio_data.enforce_ischemia_safety(merged)["urgent_flags"]


def test_ecg_tidy_leaves_good_readings_alone_and_drops_non_readings():
    good = {"rhythm": "AF", "ischemia": {"st_elevation_leads": ["II"]}, "urgent_flags": [], "other_findings": None}
    assert _tidy(json.loads(json.dumps(good))) == good
    assert _tidy({"ischemia": {"st_elevation_leads": "none"}})["ischemia"]["st_elevation_leads"] == []
    assert [_tidy(x) for x in (None, [], {}, "text")] == [None] * 4
