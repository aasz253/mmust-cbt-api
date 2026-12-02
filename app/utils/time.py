from datetime import datetime, timezone


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def seconds_remaining(deadline: datetime, now: datetime | None = None) -> int:
    now = ensure_utc(now or datetime.now(timezone.utc))
    return max(0, int((ensure_utc(deadline) - now).total_seconds()))
