"""Resolve local daily sync times to unique UTC instants."""

from datetime import UTC, datetime, time, timedelta


def enabled_times(options: dict) -> list[str]:
    if not options["automatic_sync"]:
        return []
    return sorted({
        time.fromisoformat(options[f"{slot}_time"]).isoformat()
        for slot in ("first", "second") if options[f"{slot}_enabled"]
    })


def surrounding_slots(local_now: datetime, times: list[str]) -> tuple[datetime, datetime]:
    """Skip nonexistent wall times and use only the first occurrence of a fold."""
    now = local_now.astimezone(UTC)
    slots = []
    # Include an extra day on each side for a slot skipped by a DST transition.
    for offset in range(-2, 3):
        day = local_now.date() + timedelta(days=offset)
        for value in times:
            wall = datetime.combine(day, time.fromisoformat(value))
            instant = wall.replace(tzinfo=local_now.tzinfo, fold=0).astimezone(UTC)
            if instant.astimezone(local_now.tzinfo).replace(tzinfo=None) == wall:
                slots.append(instant)
    return max(t for t in slots if t <= now), min(t for t in slots if t > now)
