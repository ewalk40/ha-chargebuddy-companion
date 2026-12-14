"""Match local vehicle changes to qualifying charges, newest first."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal

from .sessions import ChargeEvent


@dataclass(frozen=True)
class Sample:
    value: float
    unit: str
    observed_at: datetime
    quality: Literal["close", "estimated", "stationary"]


@dataclass(frozen=True)
class ChargeMatch:
    event_id: str
    start_soc: Sample | None
    end_soc: Sample | None
    odometer: Sample | None
    distance_between: float | None
    distance_since: float | None

    @property
    def gain(self) -> float | None:
        if self.start_soc is None or self.end_soc is None:
            return None
        delta = self.end_soc.value - self.start_soc.value
        return delta if delta >= 0 else None


# Return the last reading at/before a boundary, or the first strictly after.
Lookup = Callable[[str, datetime, bool], Sample | None]
MINUTE = timedelta(minutes=1)


def _distance(before: Sample | None, after: Sample | None, unit: str) -> float | None:
    if before is None or after is None or before.observed_at >= after.observed_at:
        return None

    def convert(sample: Sample) -> float:
        if sample.unit == unit:
            return sample.value
        return sample.value * 1.609344 if unit == "km" else sample.value / 1.609344

    delta = convert(after) - convert(before)
    return delta if delta >= 0 else None


def is_arrival_pulse(event: ChargeEvent, observed_at: datetime) -> bool:
    """Allow one brief sub-Wh transfer shortly after the parked SoC reading."""
    return (
        timedelta(0) <= event.start - observed_at <= 5 * MINUTE
        and 0 < event.duration_seconds <= 10
        and event.energy_kwh < 0.001
    )


def match_charges(
    events: Sequence[ChargeEvent], lookup: Lookup, soc: str | None, odo: str | None,
    now: datetime, stationary: Callable[[datetime, datetime, Sample], bool],
    limit: int | None = 50,
) -> tuple[ChargeMatch, ...]:
    """Use one extra event as the baseline for bounded history."""
    def mileage(at: datetime) -> Sample | None:
        sample = lookup(odo, at, False) if odo else None
        if sample and sample.unit in ("mi", "km") and at - sample.observed_at <= timedelta(days=7):
            return sample
        return None

    odometers = [mileage(event.start) for event in events]
    matches = []
    for index, event in enumerate(events[:limit]):
        previous = events[index + 1] if index + 1 < len(events) else None
        following = events[index - 1] if index else None
        midpoint = event.start + (event.end - event.start) / 2
        start = end = None
        if soc:
            before = lookup(soc, event.start, False)
            after = lookup(soc, event.start, True)
            older = before
            if before and (before.unit != "%" or event.start - before.observed_at > 120 * MINUTE
                           or (previous and before.observed_at < previous.end)):
                before = None
            if after and (after.unit != "%" or after.observed_at >= midpoint
                          or after.observed_at - event.start > 5 * MINUTE):
                after = None
            start = before
            if after:
                delay = after.observed_at - event.start
                if not before or (delay <= MINUTE and delay < event.start - before.observed_at):
                    start = after
            candidates = [
                s for s in (lookup(soc, event.end, False), lookup(soc, event.end, True))
                if s and s.unit == "%" and midpoint <= s.observed_at
                and abs(s.observed_at - event.end) <= 10 * MINUTE
                and (not following or s.observed_at < following.start)
            ]
            end = min(candidates, key=lambda s: abs(s.observed_at - event.end), default=None)

            # Stationary checks all stored transfers, including those hidden by
            # the display filter. Do not veto the visible predecessor separately.
            if (start is None and older and older.unit == "%" and odo
                    and 120 * MINUTE < event.start - older.observed_at <= timedelta(days=1)
                    and (not end or older.value <= end.value)):
                # The last arrival update can trail the battery change by a few minutes.
                anchor = mileage(older.observed_at + 5 * MINUTE)
                if (anchor and abs(anchor.observed_at - older.observed_at) <= 5 * MINUTE
                        and stationary(older.observed_at, event.start, anchor)):
                    start = replace(older, quality="stationary")

        meter = odometers[index]
        between = since = None
        if meter and previous and previous.end <= event.start:
            between = _distance(odometers[index + 1], meter, meter.unit)
        if meter and index == 0:
            current = mileage(now)
            if current and current.observed_at >= event.end:
                since = _distance(meter, current, meter.unit)
        matches.append(ChargeMatch(event.event_id, start, end, meter, between, since))
    return tuple(matches)
