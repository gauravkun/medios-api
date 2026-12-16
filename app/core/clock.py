"""Time helpers."""

from datetime import datetime, timezone


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt=None):
    return (dt or now_utc()).isoformat()
