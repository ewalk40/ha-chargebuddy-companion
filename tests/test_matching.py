"""Match synthetic charger and vehicle data through the real local store."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from custom_components.chargebuddy_companion.coordinator import ChargeCoordinator, SyncError
from custom_components.chargebuddy_companion.sessions import ChargeEvent
from custom_components.chargebuddy_companion.storage import HistoryStore, VehicleGap, VehicleReading

ODO = "sensor.distance"
SOC = "sensor.battery"
HOUR = timedelta(hours=1)
MIN = timedelta(minutes=1)
START = datetime.now(UTC) - 6 * HOUR
END = START + 4 * HOUR


def charge(key, start, energy=30):
    return ChargeEvent("charger", key, "parent", None, None, start, start + 4 * HOUR,
                       energy, None, None)


def soc(at, value):
    return VehicleReading(SOC, at, value, "%")


def odo(at, value, unit="mi"):
    return VehicleReading(ODO, at, value, unit)


class MatchingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        hass = SimpleNamespace(config=SimpleNamespace(path=root.joinpath),
                               async_add_executor_job=asyncio.to_thread)
        self.store = HistoryStore(hass, "example")
        await self.store.async_upsert([charge("latest", START), charge("first", START - 48 * HOUR)])

    async def matches(self, threshold=1):
        return (await self.store.async_history("charger", threshold, soc=SOC, odo=ODO)).matches

    async def test_parked_before_scheduled_charge(self):
        arrival = START - 225 * MIN
        await self.store.async_save_readings([
            soc(arrival, 57.5), odo(arrival + 3 * MIN, 12345), soc(END, 90),
        ])
        latest = (await self.matches())[0]
        self.assertEqual(latest.start_soc.quality, "stationary")
        self.assertEqual(latest.start_soc.observed_at, arrival)
        self.assertEqual(latest.gain, 32.5)
        self.assertIsNone((await self.store.async_history("charger", soc=SOC)).matches[0].start_soc)
        await self.store.async_save_readings([soc(START + 2 * MIN, 58)])
        self.assertEqual((await self.matches())[0].start_soc.value, 58)

    async def test_arrival_pulse_preserves_match_and_history(self):
        arrival = START - timedelta(hours=3, minutes=47, seconds=1.753)
        pulse = arrival + timedelta(seconds=233.613)
        tiny = replace(charge("pulse", pulse, 0.000164), end=pulse + timedelta(seconds=4.952))
        await self.store.async_save_readings([
            soc(arrival, 57.5), odo(arrival + 2 * MIN, 100), soc(END, 90),
        ])
        await self.store.async_upsert([tiny])
        for threshold, count in ((0, 3), (1, 2)):
            matches = await self.matches(threshold)
            self.assertEqual(len(matches), count)
            self.assertEqual(matches[0].start_soc.quality, "stationary")
            self.assertEqual(matches[0].gain, 32.5)
        self.assertEqual((await self.store.async_history("charger", 0)).recent[1], tiny)
        await self.store.async_save_readings([VehicleGap(SOC, START - HOUR)])
        self.assertIsNone((await self.matches())[0].start_soc)

    async def test_only_one_brief_sub_wh_arrival_transfer_is_allowed(self):
        arrival = START - 4 * HOUR
        await self.store.async_save_readings([soc(arrival, 50), odo(arrival, 100)])
        pulse = replace(charge("pulse", arrival + MIN, 0.0002),
                        end=arrival + MIN + timedelta(seconds=6))
        for blocked in (replace(pulse, energy_kwh=0.001),
                        replace(pulse, end=pulse.start + timedelta(seconds=10.1)),
                        replace(pulse, start=pulse.start + 6 * MIN, end=pulse.end + 6 * MIN)):
            await self.store.async_upsert([blocked])
            for threshold in (0, 1):
                self.assertIsNone((await self.matches(threshold))[0].start_soc)
        await self.store.async_upsert([pulse, replace(pulse, event_id="second",
                                                     start=pulse.start + MIN, end=pulse.end + MIN)])
        self.assertIsNone((await self.matches())[0].start_soc)

    async def test_stationary_boundaries(self):
        arrival = START - 24 * HOUR
        await self.store.async_save_readings([soc(arrival - MIN, 50), odo(arrival, 100)])
        self.assertIsNone((await self.matches())[0].start_soc)
        await self.store.async_save_readings([soc(arrival, 50), odo(arrival + 5 * MIN, 101)])
        self.assertEqual((await self.matches())[0].start_soc.quality, "stationary")
        await self.store.async_save_readings([odo(arrival + 6 * MIN, 102), odo(START - MIN, 101)])
        self.assertIsNone((await self.matches())[0].start_soc)

    async def test_stationary_requires_evidence(self):
        arrival = START - 4 * HOUR
        await self.store.async_save_readings([soc(arrival, 65), odo(arrival - HOUR, 100)])
        self.assertIsNone((await self.matches())[0].start_soc)
        await self.store.async_save_readings([odo(arrival, 100), soc(END, 60)])
        self.assertIsNone((await self.matches())[0].start_soc)
        await self.store.async_save_readings([soc(END, 80)])
        self.assertEqual((await self.matches())[0].start_soc.value, 65)
        await self.store.async_upsert([replace(charge("small", START - HOUR, 0.2), end=START - MIN)])
        self.assertIsNone((await self.matches())[0].start_soc)

    async def test_known_gap_invalidates_cached_match(self):
        arrival = START - 4 * HOUR
        await self.store.async_save_readings([soc(arrival, 55), odo(arrival, 100)])
        self.assertEqual((await self.matches())[0].start_soc.quality, "stationary")
        await self.store.async_save_readings([VehicleGap(ODO, START - HOUR)])
        self.assertIsNone((await self.matches())[0].start_soc)
        await self.store.async_save_readings([odo(START - HOUR, 100)])
        self.assertIsNone((await self.matches())[0].start_soc)

    async def test_timing_and_precision(self):
        earlier = START - 48 * HOUR
        await self.store.async_save_readings([
            soc(earlier - 38 * MIN, 67.5), soc(earlier + timedelta(seconds=13), 67),
            soc(earlier + 4 * HOUR - timedelta(seconds=7), 90),
            soc(START - 20 * MIN, 63.5), soc(START + 4 * MIN, 64),
            soc(END - timedelta(seconds=8), 90),
            odo(earlier - HOUR, 1000.12345), odo(START - 28 * HOUR, 1069.09765),
            odo(END + HOUR, 1071.25),
        ])
        latest, first = await self.matches()
        self.assertEqual(first.start_soc.quality, "close")
        self.assertEqual(first.gain, 23)
        self.assertEqual(latest.gain, 26.5)
        self.assertEqual(latest.start_soc.quality, "estimated")
        self.assertEqual(latest.end_soc.quality, "close")
        self.assertEqual(latest.odometer.quality, "estimated")
        self.assertAlmostEqual(latest.distance_between, 68.9742)
        self.assertAlmostEqual(latest.distance_since, 2.15235)
        self.assertIsNone(first.distance_since)
        self.assertIsNone(first.distance_between)

    async def test_threshold_and_units(self):
        await self.store.async_upsert([charge("small", START - 24 * HOUR, 0.6)])
        await self.store.async_save_readings([
            odo(START - 48 * HOUR, 100), odo(START - 24 * HOUR, 110),
            odo(START, 200, "km"), odo(END + MIN, 130),
        ])
        latest = (await self.matches())[0]
        self.assertAlmostEqual(latest.distance_between, 200 - 160.9344)
        self.assertAlmostEqual(latest.distance_since, 130 * 1.609344 - 200)
        self.assertAlmostEqual((await self.matches(0))[0].distance_between, 200 - 110 * 1.609344)

    async def test_stale_missing_and_unrelated(self):
        await self.store.async_save_readings([
            odo(START - 8 * 24 * HOUR, 50), soc(START - 121 * MIN, 20),
            soc(END + 11 * MIN, 80), replace(soc(START, 55), entity_id="sensor.other"),
        ])
        latest = (await self.matches())[0]
        self.assertIsNone(latest.odometer)
        self.assertIsNone(latest.start_soc)
        self.assertIsNone(latest.end_soc)
        self.assertIsNone(latest.gain)
        self.assertIsNone(latest.distance_since)
        self.assertEqual((await self.store.async_history("charger")).matches, ())

    async def test_rollback_and_decreasing_soc(self):
        await self.store.async_save_readings([
            odo(START - 48 * HOUR, 100), odo(START, 10), odo(END + MIN, 9),
            soc(START, 80), soc(END, 79),
        ])
        latest = (await self.matches())[0]
        self.assertIsNone(latest.gain)
        self.assertIsNone(latest.distance_between)
        self.assertIsNone(latest.distance_since)

    async def test_short_session_does_not_reuse_sample(self):
        await self.store.async_upsert([replace(charge("latest", START), end=START + MIN)])
        await self.store.async_save_readings([soc(START + timedelta(seconds=10), 30)])
        latest = (await self.matches())[0]
        self.assertEqual(latest.start_soc.value, 30)
        self.assertIsNone(latest.end_soc)
        self.assertIsNone(latest.gain)

    async def test_recent_limit_keeps_predecessor(self):
        starts = [START - i * 24 * HOUR for i in range(51)]
        await self.store.async_upsert([charge(str(i), t) for i, t in enumerate(starts) if i not in (0, 2)])
        await self.store.async_save_readings([odo(t, 100 - i) for i, t in enumerate(starts)])
        matches = await self.matches()
        self.assertEqual(len(matches), 50)
        self.assertEqual(matches[-1].distance_between, 1)

    async def test_sync_waits_for_local_refresh(self):
        entry = SimpleNamespace(options={"soc_entity": SOC}, data={"charger_id": "charger"})
        coordinator = ChargeCoordinator(entry, Mock(), self.store, AsyncMock())
        entered, release = asyncio.Event(), asyncio.Event()

        async def read():
            entered.set()
            await release.wait()
            return coordinator.history

        coordinator._read = read
        coordinator.status["next_allowed"] = (datetime.now(UTC) + HOUR).isoformat()
        refresh = asyncio.create_task(coordinator.async_refresh_vehicle())
        await entered.wait()
        sync = asyncio.create_task(coordinator.async_sync())
        await asyncio.sleep(0)
        release.set()
        await refresh
        with self.assertRaisesRegex(SyncError, "cooldown"):
            await sync

    async def test_refresh_is_local(self):
        entry = SimpleNamespace(options={"soc_entity": SOC}, data={"charger_id": "charger"})
        client, status = Mock(), AsyncMock()
        status.async_load.return_value = None
        coordinator = ChargeCoordinator(entry, client, self.store, status)
        await coordinator.async_load()
        listener = Mock()
        coordinator.subscribe(listener)
        await self.store.async_save_readings([soc(START, 0), soc(END, 100), odo(START, 1)])
        await coordinator.async_refresh_vehicle()
        self.assertEqual(coordinator.history.matches[0].gain, 100)
        self.assertIsNone(coordinator.history.matches[0].odometer)
        await coordinator.async_refresh_vehicle()
        listener.assert_called_once()
        self.assertFalse(client.mock_calls)
        status.async_save.assert_not_awaited()
        self.assertIsNone(coordinator.last_success)
