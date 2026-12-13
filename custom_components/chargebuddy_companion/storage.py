"""Per-entry SQLite history. Each executor job owns its connection."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path
import re
import sqlite3
from typing import TYPE_CHECKING

from .const import DOMAIN
from .sessions import ChargeEvent

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


@dataclass(frozen=True)
class History:
    count: int
    recent: tuple[ChargeEvent, ...]

    @property
    def latest(self) -> ChargeEvent | None:
        return self.recent[0] if self.recent else None


def _migrate(db: sqlite3.Connection) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 1:
        return
    if version != 0 or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
        raise RuntimeError("Unrecognized ChargeBuddy database schema")
    db.execute("""
        CREATE TABLE events (
            charger_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            parent_id TEXT NOT NULL,
            plug_in TEXT,
            plug_out TEXT,
            start TEXT NOT NULL,
            end TEXT NOT NULL CHECK (end >= start),
            energy_kwh REAL NOT NULL CHECK (energy_kwh >= 0),
            start_reason TEXT,
            end_reason TEXT,
            first_imported TEXT NOT NULL,
            last_updated TEXT NOT NULL,
            PRIMARY KEY (charger_id, event_id),
            CHECK (plug_out >= plug_in)
        )
    """)
    db.execute("CREATE INDEX recent ON events(charger_id, start DESC, event_id DESC)")
    db.execute("PRAGMA user_version = 1")


_UPSERT = """
    INSERT INTO events (
        charger_id, event_id, parent_id, plug_in, plug_out, start, end,
        energy_kwh, start_reason, end_reason, first_imported, last_updated
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(charger_id, event_id) DO UPDATE SET
        parent_id = excluded.parent_id,
        plug_in = coalesce(excluded.plug_in, events.plug_in),
        plug_out = coalesce(excluded.plug_out, events.plug_out),
        start = excluded.start,
        end = excluded.end,
        energy_kwh = excluded.energy_kwh,
        start_reason = coalesce(excluded.start_reason, events.start_reason),
        end_reason = coalesce(excluded.end_reason, events.end_reason),
        last_updated = excluded.last_updated
    WHERE events.parent_id IS NOT excluded.parent_id
       OR events.start IS NOT excluded.start OR events.end IS NOT excluded.end
       OR events.energy_kwh IS NOT excluded.energy_kwh
       OR (excluded.plug_in IS NOT NULL AND events.plug_in IS NOT excluded.plug_in)
       OR (excluded.plug_out IS NOT NULL AND events.plug_out IS NOT excluded.plug_out)
       OR (excluded.start_reason IS NOT NULL AND events.start_reason IS NOT excluded.start_reason)
       OR (excluded.end_reason IS NOT NULL AND events.end_reason IS NOT excluded.end_reason)
"""


def _utc(value: datetime) -> str:
    if value.utcoffset() is None:
        raise ValueError("Expected timezone-aware timestamp")
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def _values(event: ChargeEvent, now: str) -> tuple:
    if not all(isinstance(key, str) and key.strip()
               for key in (event.charger_id, event.event_id, event.parent_id)):
        raise ValueError("Missing event identifier")
    if type(event.energy_kwh) not in (float, int) or not isfinite(event.energy_kwh):
        raise ValueError("Invalid energy")
    return (
        event.charger_id, event.event_id, event.parent_id,
        _utc(event.plug_in) if event.plug_in else None,
        _utc(event.plug_out) if event.plug_out else None,
        _utc(event.start), _utc(event.end), event.energy_kwh,
        event.start_reason, event.end_reason, now, now,
    )


def _event(row: sqlite3.Row) -> ChargeEvent:
    return ChargeEvent(
        row["charger_id"], row["event_id"], row["parent_id"],
        datetime.fromisoformat(row["plug_in"]) if row["plug_in"] else None,
        datetime.fromisoformat(row["plug_out"]) if row["plug_out"] else None,
        datetime.fromisoformat(row["start"]), datetime.fromisoformat(row["end"]),
        row["energy_kwh"], row["start_reason"], row["end_reason"],
    )


class HistoryStore:
    """Read and update the history belonging to one config entry."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", entry_id):
            raise ValueError("Invalid config entry ID")
        self._hass = hass
        self._path = Path(hass.config.path(".storage", DOMAIN, f"{entry_id}.sqlite3"))

    @contextmanager
    def _transaction(self, *, write: bool) -> Iterator[sqlite3.Connection]:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._path)) as db, db:
            db.row_factory = sqlite3.Row
            # Serialize first-time schema creation even when the first job is a read.
            if write or db.execute("PRAGMA user_version").fetchone()[0] == 0:
                db.execute("BEGIN IMMEDIATE")
            else:
                db.execute("BEGIN")
            _migrate(db)
            yield db

    async def async_upsert(self, events: Sequence[ChargeEvent]) -> None:
        """Commit the entire window or roll it back."""
        if events:
            await self._hass.async_add_executor_job(self._upsert, tuple(events))

    def _upsert(self, events: tuple[ChargeEvent, ...]) -> None:
        with self._transaction(write=True) as db:
            now = _utc(datetime.now(UTC))
            db.executemany(_UPSERT, (_values(event, now) for event in events))

    async def async_history(self, charger_id: str, minimum_kwh: float = 1.0) -> History:
        """Count all qualifying events and return up to 50 from the same snapshot."""
        if not isfinite(minimum_kwh) or minimum_kwh < 0:
            raise ValueError("Invalid energy threshold")
        return await self._hass.async_add_executor_job(self._history, charger_id, minimum_kwh)

    def _history(self, charger_id: str, minimum_kwh: float) -> History:
        with self._transaction(write=False) as db:
            params = (charger_id, minimum_kwh)
            count = db.execute(
                "SELECT count(*) FROM events WHERE charger_id = ? AND energy_kwh >= ?",
                params,
            ).fetchone()[0]
            rows = db.execute(
                "SELECT * FROM events WHERE charger_id = ? AND energy_kwh >= ? "
                "ORDER BY start DESC, event_id DESC LIMIT 50", params,
            )
            return History(count, tuple(_event(row) for row in rows))
