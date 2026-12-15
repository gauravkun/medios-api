"""Hermetic unit tests: signed download links (HMAC) and their runtime settings."""

from urllib.parse import parse_qs

import pytest

from clinical import runtime_config as rc
from clinical import signed_urls as su

pytestmark = pytest.mark.unit

SECRET = b"s" * 32
NOW = 1_800_000_000


def _link(kind="file", rid="att-1", uid="user_a", ttl=120, secret=SECRET):
    query, exp = su.build_query(secret, kind, rid, uid, ttl, now=NOW)
    q = {k: v[0] for k, v in parse_qs(query).items()}
    return q, exp


def _ok(q, kind="file", rid="att-1", uid=None, exp=None, sig=None, secret=SECRET, now=NOW + 1):
    sig = q["sig"] if sig is None else sig
    return su.verify(secret, kind, rid, uid or q["uid"], int(exp or q["exp"]), sig, now=now)


def test_valid_link_verifies_until_expiry():
    q, exp = _link()
    assert exp == NOW + 120
    assert _ok(q)
    assert _ok(q, now=exp - 1)
    assert not _ok(q, now=exp)
    assert not _ok(q, now=exp + 500)


@pytest.mark.parametrize(
    "change",
    [
        {"rid": "att-2"},
        {"uid": "user_b"},
        {"kind": "document_pdf"},
        {"exp": NOW + 9999},
        {"sig": "A" * 43},
        {"sig": ""},
    ],
)
def test_any_changed_part_is_rejected(change):
    q, _ = _link()
    assert not _ok(q, **change)


def test_other_secret_is_rejected():
    q, _ = _link()
    assert not _ok(q, secret=b"t" * 32)


def test_unknown_kind_cannot_be_built_or_verified():
    with pytest.raises(ValueError):
        su.build_query(SECRET, "bogus", "x", "u", 60, now=NOW)
    q, _ = _link()
    assert not _ok(q, kind="bogus")


def test_ttl_is_clamped_to_the_maximum():
    _, exp = _link(ttl=10**6)
    assert exp == NOW + su.MAX_TTL_SECONDS


def test_exp_beyond_the_maximum_window_is_rejected_even_if_signed():
    exp = NOW + su.MAX_TTL_SECONDS + 100
    sig = su.sign(SECRET, "file", "att-1", "user_a", exp)
    assert not su.verify(SECRET, "file", "att-1", "user_a", exp, sig, now=NOW)


def test_secret_required_in_production_and_minimum_length():
    with pytest.raises(RuntimeError):
        rc.signed_url_secret({"APP_ENV": "production"})
    with pytest.raises(RuntimeError):
        rc.signed_url_secret({"SIGNED_URL_SECRET": "short"})
    assert rc.signed_url_secret({"APP_ENV": "production", "SIGNED_URL_SECRET": "k" * 40}) == b"k" * 40


def test_dev_secret_is_random_per_call_and_long_enough():
    a, b = rc.signed_url_secret({}), rc.signed_url_secret({})
    assert len(a) == 32 and a != b


@pytest.mark.parametrize("raw,expected", [(None, 120), ("30", 30), ("1", 10), ("99999", 900), ("abc", 120)])
def test_ttl_setting_is_clamped(raw, expected):
    env = {} if raw is None else {"SIGNED_URL_TTL_SECONDS": raw}
    assert rc.signed_url_ttl(env) == expected


@pytest.mark.parametrize(
    "env,expected",
    [
        ({}, True),
        ({"APP_ENV": "production"}, False),
        ({"APP_ENV": "production", "ALLOW_QUERY_TOKEN": "1"}, True),
        ({"ALLOW_QUERY_TOKEN": "0"}, False),
    ],
)
def test_query_token_is_off_in_production_unless_explicit(env, expected):
    assert rc.allow_query_token(env) is expected
