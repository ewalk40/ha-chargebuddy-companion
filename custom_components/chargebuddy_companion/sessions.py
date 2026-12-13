"""Validate a single charger's history before handing it to the caller."""

from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite


class InvalidHistory(ValueError):
    """A history window cannot be treated as complete."""


@dataclass(frozen=True)
class ChargeEvent:
    charger_id: str
    event_id: str
    parent_id: str
    plug_in: datetime | None
    plug_out: datetime | None
    start: datetime
    end: datetime
    energy_kwh: float
    start_reason: str | None
    end_reason: str | None

    @property
    def duration_seconds(self) -> float:
        return (self.end - self.start).total_seconds()


def history_params(charger_id: str, start: datetime, end: datetime) -> dict[str, str]:
    """Construct a single-device query without assuming a host timezone."""
    if not isinstance(charger_id, str) or not charger_id.strip() or "," in charger_id:
        raise ValueError("Expected one charger")
    if start.utcoffset() is None or end.utcoffset() is None:
        raise ValueError("History bounds must include a timezone")
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    if start >= end:
        raise ValueError("History start must precede end")
    return {
        "device_ids": charger_id,
        "start": start.isoformat().replace("+00:00", "Z"),
        "end": end.isoformat().replace("+00:00", "Z"),
    }


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str) or value[10:11] != "T":
        raise InvalidHistory
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.utcoffset() is None:
            raise InvalidHistory
        return stamp.astimezone(UTC)
    except (ValueError, OverflowError):
        raise InvalidHistory from None


def _optional_timestamp(value: object) -> datetime | None:
    return None if value is None else _timestamp(value)


def _id(record: dict) -> str:
    value = record.get("session_id")
    if not isinstance(value, str) or not value.strip():
        raise InvalidHistory
    return value


def _sessions(record: dict) -> list[dict]:
    items = record.get("sessions")
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise InvalidHistory
    return items


def _energy(value: object) -> float:
    if type(value) not in (float, int) or value < 0:
        raise InvalidHistory
    try:
        if isfinite(value):
            return float(value)
    except OverflowError:
        pass
    raise InvalidHistory


def parse_history(data: dict, charger_id: str) -> list[ChargeEvent]:
    """Reject a partial batch even if some individual events are valid."""
    success = data.get("success")
    if (
        data.get("error") != []
        or not isinstance(success, list)
        or len(success) != 1
        or not isinstance(success[0], dict)
        or success[0].get("device_id") != charger_id
    ):
        raise InvalidHistory

    events: dict[str, ChargeEvent] = {}
    for parent in _sessions(success[0]):
        parent_id = _id(parent)
        plug_in = _optional_timestamp(parent.get("plug_in"))
        plug_out = _optional_timestamp(parent.get("plug_out"))
        if plug_in and plug_out and plug_out < plug_in:
            raise InvalidHistory
        for child in _sessions(parent):
            interval = child.get("interval")
            if not isinstance(interval, dict):
                raise InvalidHistory
            start = _timestamp(interval.get("start"))
            end = _timestamp(interval.get("end"))
            if end < start:
                raise InvalidHistory
            reasons = child.get("start_reason"), child.get("end_reason")
            if any(reason is not None and not isinstance(reason, str) for reason in reasons):
                raise InvalidHistory
            event = ChargeEvent(
                charger_id, _id(child), parent_id, plug_in, plug_out, start, end,
                _energy(child.get("energy_kwhs")), *reasons,
            )
            if event.event_id in events and events[event.event_id] != event:
                raise InvalidHistory
            events[event.event_id] = event
    return sorted(events.values(), key=lambda event: (event.start, event.event_id), reverse=True)
