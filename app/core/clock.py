"""Time helpers."""

from datetime import datetime, timedelta, timezone

# Times are stored in UTC. Printed dates are the clinic's day; India has one time zone and no summer time.
CLINIC_ZONE = timezone(timedelta(hours=5, minutes=30))


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt=None):
    return (dt or now_utc()).isoformat()


def clinic_day(stored: str | None) -> str:
    """The calendar day in the clinic for a stored time; "" when there is none. A bare date is already a day."""
    text = str(stored or "")
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return text[:10]
    return when.astimezone(CLINIC_ZONE).date().isoformat() if when.tzinfo and len(text) > 10 else text[:10]
