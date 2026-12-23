"""Clinic-local "today" over UTC storage."""

from datetime import datetime, timezone

from app.core.clock import clinic_today


def test_today_is_the_clinic_day_not_the_utc_day():
    # 02:00 on 24 Dec in India is still 23 Dec in UTC.
    day = clinic_today(datetime(2026, 12, 23, 20, 30, tzinfo=timezone.utc))
    assert day == {"$gte": "2026-12-23T18:30:00+00:00", "$lt": "2026-12-24T18:30:00+00:00"}
    for inside in ("2026-12-23T18:30:00+00:00", "2026-12-23T20:00:00.5+00:00", "2026-12-24"):
        assert day["$gte"] <= inside < day["$lt"]
    for outside in ("2026-12-23T18:29:59+00:00", "2026-12-23", "2026-12-24T18:30:00+00:00"):
        assert not day["$gte"] <= outside < day["$lt"]
