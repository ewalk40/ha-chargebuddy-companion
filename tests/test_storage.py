"""Exercise the actual SQLite file through a stand-in for HA's executor."""

import asyncio
from contextlib import closing
from dataclasses import replace
from datetime import timedelta, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from custom_components.chargebuddy_companion.sessions import parse_history
from custom_components.chargebuddy_companion.storage import HistoryStore, VehicleReading

CHARGER = "example-charger"


class StorageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.hass = SimpleNamespace(
            config=SimpleNamespace(path=root.joinpath),
            async_add_executor_job=asyncio.to_thread,
        )
        self.store = HistoryStore(self.hass, "entry1")
        self.path = root / ".storage" / "chargebuddy_companion" / "entry1.sqlite3"
        sample = Path(__file__).parent / "fixtures" / "sessions.json"
        self.events = parse_history(json.loads(sample.read_text(encoding="utf-8")), CHARGER)

    async def test_overlap_restart_and_filter(self):
        self.assertIsNone((await self.store.async_history(CHARGER)).latest)
        await self.store.async_upsert(self.events[:2])
        await self.store.async_upsert(self.events[1:])
        await self.store.async_upsert(self.events)
        await self.store.async_upsert([])
        reopened = HistoryStore(self.hass, "entry1")
        default = await reopened.async_history(CHARGER)
        self.assertEqual(default.count, 1)
        self.assertEqual(default.latest, self.events[1])
        all_events = await reopened.async_history(CHARGER, 0)
        self.assertEqual(all_events.recent, tuple(self.events))
        self.assertEqual(all_events.count, 3)
        self.assertIsNone((await reopened.async_history(CHARGER, 100)).latest)

    async def test_vehicle_upgrade_and_replay(self):
        await self.store.async_upsert(self.events)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE vehicle_readings")
            db.execute("PRAGMA user_version = 1")
        self.assertEqual((await self.store.async_history(CHARGER, 0)).recent, tuple(self.events))
        instant = self.events[1].start
        miles = VehicleReading("sensor.distance", instant, 123.456789, "mi")
        soc = VehicleReading("sensor.battery", instant, 65, "%")
        await self.store.async_save_readings([miles, soc])
        local = instant.astimezone(timezone(timedelta(hours=-5)))
        await HistoryStore(self.hass, "entry1").async_save_readings([
            miles, replace(soc, observed_at=local, value=65.5),
            VehicleReading("sensor.other", instant, 201, "km"),
        ])
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute("SELECT value, unit, observed_at FROM vehicle_readings ORDER BY entity_id")
            stamp = instant.isoformat(timespec="microseconds")
            self.assertEqual(list(rows), [(65.5, "%", stamp), (123.456789, "mi", stamp),
                                          (201, "km", stamp)])

    def test_vehicle_validation(self):
        instant = self.events[1].start
        for value, unit in [(-1, "mi"), (101, "%"), (float("nan"), "km"),
                            (float("inf"), "mi"), (True, "%"), (10, "kWh")]:
            with self.assertRaises(ValueError):
                VehicleReading("sensor.example", instant, value, unit)
        with self.assertRaises(ValueError):
            VehicleReading("sensor.example", instant.replace(tzinfo=None), 0, "mi")

    async def test_correction_and_metadata(self):
        event = self.events[1]
        await self.store.async_upsert([event])
        old = "2000-01-01T00:00:00.000000+00:00"
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
            db.execute("UPDATE events SET first_imported=?, last_updated=?", (old, old))
        query = "SELECT first_imported, last_updated FROM events"
        await self.store.async_upsert([event])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute(query).fetchone(), (old, old))
        await self.store.async_upsert([replace(event, energy_kwh=1.0, plug_out=None, end_reason=None)])
        result = await self.store.async_history(CHARGER)
        self.assertEqual(result.recent, (replace(event, energy_kwh=1.0),))
        with closing(sqlite3.connect(self.path)) as db:
            first, updated = db.execute(query).fetchone()
            self.assertEqual(first, old)
            self.assertGreater(updated, first)

    async def test_rollback(self):
        event = self.events[1]
        await self.store.async_upsert([event])
        for invalid, error in [
            (replace(event, energy_kwh=-1), sqlite3.IntegrityError),
            (replace(event, end=event.start - timedelta(seconds=1)), sqlite3.IntegrityError),
            (replace(event, energy_kwh=float("inf")), ValueError),
            (replace(event, start=event.start.replace(tzinfo=None)), ValueError),
        ]:
            with self.assertRaises(error):
                await self.store.async_upsert([self.events[0], replace(event, energy_kwh=2), invalid])
            self.assertEqual((await self.store.async_history(CHARGER, 0)).recent, (event,))

    async def test_isolation(self):
        event = self.events[1]
        await self.store.async_upsert([event, replace(event, charger_id="other", energy_kwh=2)])
        self.assertEqual((await self.store.async_history(CHARGER)).latest, event)
        self.assertEqual((await self.store.async_history("other")).latest.energy_kwh, 2)
        other = HistoryStore(self.hass, "entry2")
        self.assertEqual((await other.async_history(CHARGER)).count, 0)
        with self.assertRaises(ValueError):
            HistoryStore(self.hass, "../entry1")

    async def test_bounded_history_and_ties(self):
        event = self.events[1]
        await self.store.async_upsert([replace(event, event_id=f"{i:02}") for i in range(60)])
        result = await self.store.async_history(CHARGER)
        self.assertEqual(result.count, 60)
        self.assertEqual(len(result.recent), 50)
        self.assertEqual(result.latest.event_id, "59")
        self.assertEqual(result.recent[-1].event_id, "10")

    async def test_concurrent_imports_and_utc(self):
        event = self.events[1]
        local = event.start.astimezone(timezone(timedelta(hours=-5)))
        await asyncio.gather(
            self.store.async_upsert([replace(event, start=local, plug_out=None)]),
            self.store.async_upsert(self.events),
        )
        self.assertEqual((await self.store.async_history(CHARGER, 0)).recent, tuple(self.events))
        with closing(sqlite3.connect(self.path)) as db:
            stamp = db.execute("SELECT start FROM events WHERE event_id=?", (event.event_id,)).fetchone()[0]
            self.assertEqual(stamp, event.start.isoformat(timespec="microseconds"))

    async def test_future_schema_is_preserved(self):
        await self.store.async_upsert(self.events)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA user_version = 99")
        with self.assertRaises(RuntimeError):
            await self.store.async_upsert([replace(self.events[0], energy_kwh=20)])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 99)
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 3)
