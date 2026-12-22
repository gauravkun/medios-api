"""Hermetic unit tests: the instruction bundles are complete, labelled as draft and usable in a saved plan (ADR-029)."""

import re

import pytest

from app.clinical.prescription import InstructionIn
from app.data.instruction_bundles import BUNDLES

pytestmark = pytest.mark.unit
ITEMS = [(b["key"], i) for b in BUNDLES for i in b["items"]]


def test_expected_bundles_are_draft_and_versioned():
    assert [b["key"] for b in BUNDLES] == [
        "masld",
        "type_2_diabetes",
        "hypertension",
        "chronic_general",
        "home_measures",
    ]
    assert all(b["review_status"] == "draft" and b["version"] >= 1 and b["title"] and b["items"] for b in BUNDLES)


@pytest.mark.parametrize("key,item", ITEMS, ids=[f"{k}-{i['id']}" for k, i in ITEMS])
def test_item_is_short_sourced_and_fits_a_plan(key, item):
    assert item["basis"] and re.fullmatch(r"[a-z0-9_]{1,64}", item["id"])
    assert len(item["text"]) <= 250
    saved = InstructionIn(bundle_key=key, item_id=item["id"], text=item["text"])
    assert saved.text == item["text"]


def test_one_id_means_one_wording():
    wording: dict[str, str] = {}
    for key, item in ITEMS:
        assert wording.setdefault(item["id"], item["text"]) == item["text"], (key, item["id"])
    for b in BUNDLES:
        ids = [i["id"] for i in b["items"]]
        assert len(ids) == len(set(ids)), b["key"]
