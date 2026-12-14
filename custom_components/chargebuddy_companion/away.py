"""Evidence of charging outside recorded home events. No location data."""

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
import sqlite3

from .sessions import ChargeEvent

BUFFER = timedelta(minutes=10)
WINDOW = timedelta(hours=6)
RISE_PP = 5


@dataclass(frozen=True)
class ChargingSignal:
    entity_id: str
    observed_at: datetime


def suspected(
    db: sqlite3.Connection, events: tuple[ChargeEvent, ...], soc: str | None,
    status: str | None,
) -> frozenset[str]:
    """Return later event IDs for affected intervals, once per interval."""
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    flagged = set()
    for later, earlier in zip(events, events[1:]):
        start, end = earlier.end + BUFFER, later.start - BUFFER
        if start >= end:
            continue
        bounds = (start.isoformat(timespec="microseconds"), end.isoformat(timespec="microseconds"))
        home = [
            (datetime.fromisoformat(a) - BUFFER, datetime.fromisoformat(b) + BUFFER)
            for a, b in db.execute(
                "SELECT start, end FROM events WHERE charger_id=? AND start < ? AND end > ?",
                (later.charger_id, later.start.isoformat(timespec="microseconds"),
                 earlier.end.isoformat(timespec="microseconds")),
            )
        ]
        if status and "charging_signals" in tables:
            signals = db.execute(
                "SELECT observed_at FROM charging_signals WHERE entity_id=? AND observed_at BETWEEN ? AND ?",
                (status, *bounds),
            )
            if any(not any(a <= datetime.fromisoformat(t) <= b for a, b in home) for t, in signals):
                flagged.add(later.event_id)
                continue
        if not soc:
            continue
        query = ("SELECT observed_at, value FROM vehicle_readings WHERE entity_id=? "
                 "AND observed_at BETWEEN ? AND ? AND unit='%'")
        params = (soc, *bounds)
        if "vehicle_gaps" in tables:
            query += (" UNION ALL SELECT observed_at, NULL FROM vehicle_gaps WHERE entity_id=? "
                      "AND observed_at BETWEEN ? AND ?")
            params *= 2
        lows: deque[tuple[datetime, float]] = deque()
        for stamp, value in db.execute(query + " ORDER BY observed_at", params):
            at = datetime.fromisoformat(stamp)
            if value is None or any(a <= at <= b for a, b in home):
                lows.clear()
                continue
            while lows and (at - lows[0][0] > WINDOW or any(lows[0][0] < b <= at for _, b in home)):
                lows.popleft()
            if lows and value - lows[0][1] >= RISE_PP:
                flagged.add(later.event_id)
                break
            while lows and lows[-1][1] >= value:
                lows.pop()
            lows.append((at, value))
    return frozenset(flagged)
