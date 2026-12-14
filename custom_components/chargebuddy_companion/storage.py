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
from .matching import ChargeMatch, Sample, is_arrival_pulse, match_charges
from .sessions import ChargeEvent

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


@dataclass(frozen=True)
class VehicleReading:
    entity_id: str
    observed_at: datetime
    value: float
    unit: str

    def __post_init__(self) -> None:
        if not self.entity_id.startswith("sensor.") or not self.entity_id[7:].strip():
            raise ValueError("Expected a sensor entity")
        if self.observed_at.utcoffset() is None:
            raise ValueError("Expected timezone-aware timestamp")
        if type(self.value) not in (float, int) or not isfinite(self.value) or self.value < 0:
            raise ValueError("Invalid vehicle reading")
        if self.unit not in ("mi", "km", "%") or (self.unit == "%" and self.value > 100):
            raise ValueError("Invalid vehicle unit or percentage")


@dataclass(frozen=True)
class VehicleGap:
    """A known break in vehicle history. Never treat it as a numeric sample."""

    entity_id: str
    observed_at: datetime


@dataclass(frozen=True)
class History:
    count: int
    recent: tuple[ChargeEvent, ...]
    matches: tuple[ChargeMatch, ...] = ()

    @property
    def latest(self) -> ChargeEvent | None:
        return self.recent[0] if self.recent else None


def _migrate(db: sqlite3.Connection) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 2:
        return
    if version == 0 and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
        _create_events(db)
    elif version != 1:
        raise RuntimeError("Unrecognized ChargeBuddy database schema")
    db.execute("""
        CREATE TABLE vehicle_readings (
            entity_id TEXT NOT NULL,
            unit TEXT NOT NULL CHECK (unit IN ('mi', 'km', '%')),
            observed_at TEXT NOT NULL,
            value REAL NOT NULL CHECK (value >= 0 AND (unit != '%' OR value <= 100)),
            PRIMARY KEY (entity_id, observed_at)
        ) WITHOUT ROWID
    """)
    db.execute("PRAGMA user_version = 2")


def _create_events(db: sqlite3.Connection) -> None:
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
            # Serialize migrations even when the first job is a read.
            if write or db.execute("PRAGMA user_version").fetchone()[0] < 2:
                db.execute("BEGIN IMMEDIATE")
            else:
                db.execute("BEGIN")
            _migrate(db)
            yield db

    async def async_save_readings(self, readings: Sequence[VehicleReading | VehicleGap]) -> None:
        """Merge samples from the same sensor and instant in one transaction."""
        if readings:
            await self._hass.async_add_executor_job(self._save_readings, tuple(readings))

    def _save_readings(self, readings: tuple[VehicleReading | VehicleGap, ...]) -> None:
        with self._transaction(write=True) as db:
            gaps = [(r.entity_id, _utc(r.observed_at)) for r in readings if isinstance(r, VehicleGap)]
            if gaps:
                # Optional metadata keeps the schema 2 tables readable by beta.1.
                db.execute("""
                    CREATE TABLE IF NOT EXISTS vehicle_gaps (
                        entity_id TEXT NOT NULL, observed_at TEXT NOT NULL,
                        PRIMARY KEY (entity_id, observed_at)
                    ) WITHOUT ROWID
                """)
                db.executemany("INSERT OR IGNORE INTO vehicle_gaps VALUES (?, ?)", gaps)
            db.executemany("""
                INSERT INTO vehicle_readings (entity_id, observed_at, value, unit)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(entity_id, observed_at) DO UPDATE SET
                    value = excluded.value, unit = excluded.unit
            """, ((r.entity_id, _utc(r.observed_at), r.value, r.unit)
                  for r in readings if isinstance(r, VehicleReading)))

    async def async_upsert(self, events: Sequence[ChargeEvent]) -> None:
        """Commit the entire window or roll it back."""
        if events:
            await self._hass.async_add_executor_job(self._upsert, tuple(events))

    def _upsert(self, events: tuple[ChargeEvent, ...]) -> None:
        with self._transaction(write=True) as db:
            now = _utc(datetime.now(UTC))
            db.executemany(_UPSERT, (_values(event, now) for event in events))

    async def async_history(
        self, charger_id: str, minimum_kwh: float = 1.0, *,
        soc: str | None = None, odo: str | None = None,
    ) -> History:
        """Count all qualifying events and return up to 50 from the same snapshot."""
        if not isfinite(minimum_kwh) or minimum_kwh < 0:
            raise ValueError("Invalid energy threshold")
        return await self._hass.async_add_executor_job(self._history, charger_id, minimum_kwh, soc, odo)

    def _history(
        self, charger_id: str, minimum_kwh: float, soc: str | None, odo: str | None
    ) -> History:
        with self._transaction(write=False) as db:
            params = (charger_id, minimum_kwh)
            count = db.execute(
                "SELECT count(*) FROM events WHERE charger_id = ? AND energy_kwh >= ?",
                params,
            ).fetchone()[0]
            rows = db.execute(
                "SELECT * FROM events WHERE charger_id = ? AND energy_kwh >= ? "
                "ORDER BY start DESC, event_id DESC LIMIT 51", params,
            )
            events = tuple(_event(row) for row in rows)

            def lookup(entity: str, at: datetime, after: bool) -> Sample | None:
                # Both directions use the (entity_id, observed_at) primary key.
                direction = "> ? ORDER BY observed_at ASC" if after else "<= ? ORDER BY observed_at DESC"
                row = db.execute(
                    "SELECT value, unit, observed_at FROM vehicle_readings "
                    f"WHERE entity_id = ? AND observed_at {direction} LIMIT 1",
                    (entity, _utc(at)),
                ).fetchone()
                if row is None:
                    return None
                stamp = datetime.fromisoformat(row["observed_at"])
                close = abs((stamp - at).total_seconds()) <= 60
                return Sample(row["value"], row["unit"], stamp, "close" if close else "estimated")

            def stationary(at: datetime, start: datetime, anchor: Sample) -> bool:
                # Check the entire interval, including changes that later reversed.
                if db.execute("""
                    SELECT 1 FROM vehicle_readings WHERE entity_id = ?
                    AND observed_at > ? AND observed_at <= ? AND (value != ? OR unit != ?) LIMIT 1
                """, (odo, _utc(anchor.observed_at), _utc(start), anchor.value, anchor.unit)).fetchone():
                    return False
                transfers = db.execute("""
                    SELECT * FROM events WHERE charger_id = ? AND start < ? AND end > ? LIMIT 2
                """, (charger_id, _utc(start), _utc(at))).fetchall()
                if len(transfers) > 1 or (transfers and not is_arrival_pulse(_event(transfers[0]), at)):
                    return False
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='vehicle_gaps'").fetchone():
                    if db.execute("""
                        SELECT 1 FROM vehicle_gaps WHERE entity_id IN (?, ?)
                        AND observed_at >= ? AND observed_at <= ? LIMIT 1
                    """, (soc, odo, _utc(min(at, anchor.observed_at)), _utc(start))).fetchone():
                        return False
                return True

            matches = ()
            if soc or odo:
                matches = match_charges(events, lookup, soc, odo, datetime.now(UTC), stationary)
            return History(count, events[:50], matches)
