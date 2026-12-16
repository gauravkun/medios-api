"""Hermetic unit tests: environment switches that decide whether demo data exists."""

import pytest

from app.core import runtime_config as rc

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "env,expected",
    [
        ({}, "development"),
        ({"APP_ENV": "  Production "}, "production"),
        ({"APP_ENV": ""}, "development"),
    ],
)
def test_app_env_normalised_with_development_default(env, expected):
    assert rc.app_env(env) == expected


@pytest.mark.parametrize("value", ["production", "PROD", " prod "])
def test_production_spellings(value):
    assert rc.is_production({"APP_ENV": value})


def test_demo_seeding_defaults_on_in_development():
    assert rc.demo_seed_enabled({}) is True
    assert rc.demo_seed_enabled({"APP_ENV": "staging"}) is True


@pytest.mark.parametrize("flag", ["0", "false", "No", "OFF"])
def test_demo_seeding_can_be_switched_off(flag):
    assert rc.demo_seed_enabled({"SEED_DEMO": flag}) is False


@pytest.mark.parametrize("flag", ["1", "true", "yes", "on"])
def test_seed_flag_cannot_override_production(flag):
    assert rc.demo_seed_enabled({"APP_ENV": "production", "SEED_DEMO": flag}) is False
