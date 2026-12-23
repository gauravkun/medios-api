"""Time helpers."""

from datetime import datetime, timedelta, timezone

# Times are stored in UTC. Printed dates are the clinic's day; India has one time zone and no summer time.
CLINIC_ZONE = timezone(timedelta(hours=5, minutes=30))


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt=None):
    return (dt or now_utc()).isoformat()


def clinic_today(now: datetime | None = None) -> dict[str, str]:
    """Mongo range for "today" at the clinic, over times stored as UTC ISO strings (or bare dates)."""
    start = (now or now_utc()).astimezone(CLINIC_ZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    return {
        "$gte": iso(start.astimezone(timezone.utc)),
        "$lt": iso((start + timedelta(days=1)).astimezone(timezone.utc)),
    }


def clinic_day(stored: str | None) -> str:
    """The calendar day in the clinic for a stored time; "" when there is none. A bare date is already a day."""
    text = str(stored or "")
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return text[:10]
    return when.astimezone(CLINIC_ZONE).date().isoformat() if when.tzinfo and len(text) > 10 else text[:10]
