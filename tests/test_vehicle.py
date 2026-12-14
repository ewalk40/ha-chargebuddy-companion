"""Offline tests for optional vehicle state collection."""

import asyncio
from datetime import UTC, datetime, timedelta
import sqlite3
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.chargebuddy_companion import vehicle

ODO = "sensor.odometer"
SOC = "sensor.charge"
NOW = datetime.now(UTC)


def state(entity=SOC, value="90", unit="%", when=NOW):
    return SimpleNamespace(entity_id=entity, state=value, last_changed=when,
                           attributes={"unit_of_measurement": unit})


class VehicleTests(unittest.IsolatedAsyncioTestCase):
    def test_active_signals(self):
        entity = "binary_sensor.charging"
        sources = {entity: ("charging",)}
        for value in ("on", "Charging"):
            self.assertEqual(vehicle._observation(state(entity, value), sources),
                             vehicle.ChargingSignal(entity, NOW))
        for value in ("off", "plugged_in", "not_charging", "unknown"):
            self.assertIsNone(vehicle._observation(state(entity, value), sources))

    def setUp(self):
        self.hass = MagicMock()
        self.hass.config.components = {"recorder"}
        self.hass.states.get.side_effect = {SOC: state(), ODO: None}.get
        self.entry = MagicMock()
        self.entry.options = {"soc_entity": SOC, "odometer_entity": ODO, "initial_days": 4}
        self.tasks = []

        def create(hass, coro, name):
            self.tasks.append(asyncio.create_task(coro))

        self.entry.async_create_task.side_effect = create
        self.entry.async_create_background_task.side_effect = create
        self.store = AsyncMock()
        self.track = MagicMock()
        self.history = MagicMock(return_value={})
        self.executor = AsyncMock(side_effect=lambda fn, *args: fn(*args))
        recorder = SimpleNamespace(async_add_executor_job=self.executor)
        self.enterContext(patch.dict(sys.modules, {
            "homeassistant": MagicMock(),
            "homeassistant.core": SimpleNamespace(callback=lambda fn: fn),
            "homeassistant.helpers": MagicMock(),
            "homeassistant.helpers.event": SimpleNamespace(async_track_state_change_event=self.track),
            "homeassistant.components": MagicMock(),
            "homeassistant.components.recorder": SimpleNamespace(get_instance=lambda hass: recorder),
            "homeassistant.components.recorder.history": SimpleNamespace(get_significant_states=self.history),
        }))

    async def start(self):
        vehicle.start_vehicle_collection(self.hass, self.entry, self.store)
        await asyncio.gather(*self.tasks)

    async def change(self, new, old=None):
        self.track.call_args.args[2](SimpleNamespace(data={"old_state": old, "new_state": new}))
        await asyncio.gather(*self.tasks)

    async def test_no_selection(self):
        self.entry.options = {}
        await self.start()
        self.track.assert_not_called()
        self.assertFalse(self.tasks)

    async def test_recovery(self):
        self.history.return_value = {ODO: [state(ODO, "123.456", "km"), state(ODO, "bad", "km")]}
        await self.start()
        self.assertEqual(self.history.call_count, 2)
        recent, older = self.history.call_args_list
        self.assertEqual(recent.args[2] - recent.args[1], timedelta(days=3))
        self.assertEqual(older.args[2], recent.args[1])
        self.assertEqual(older.args[2] - older.args[1], timedelta(days=1))
        self.assertEqual(recent.kwargs, {"entity_ids": [ODO, SOC], "include_start_time_state": False})
        self.store.async_save_readings.assert_any_await([vehicle.VehicleReading(ODO, NOW, 123.456, "km"), vehicle.VehicleGap(ODO, NOW)])
        self.store.async_save_readings.assert_any_await([vehicle.VehicleReading(SOC, NOW, 90, "%")])

    async def test_live_without_recorder(self):
        self.hass.config.components.clear()
        self.entry.options = {"odometer_entity": ODO}
        await self.start()
        self.entry.async_on_unload.assert_called_once_with(self.track.return_value)
        self.assertEqual(self.track.call_args.args[1], [ODO])
        self.executor.assert_not_called()
        await self.change(None)
        await self.change(state())
        await self.change(state(ODO, "1", "mi"), state(ODO, "1", "mi"))
        self.store.async_save_readings.assert_not_awaited()
        await self.change(state(ODO, "1.23", "mi"))
        self.store.async_save_readings.assert_awaited_once_with([vehicle.VehicleReading(ODO, NOW, 1.23, "mi")])

    async def test_unavailable_breaks_continuity(self):
        self.hass.config.components.clear()
        await self.start()
        await self.change(state(value="unavailable"))
        self.store.async_save_readings.assert_awaited_with([vehicle.VehicleGap(SOC, NOW)])

    async def test_failures_are_isolated(self):
        self.history.side_effect = RuntimeError("private identifier")
        self.store.async_save_readings.side_effect = [sqlite3.Error("private identifier"), None]
        with self.assertLogs(vehicle.__name__, level="WARNING") as logs:
            await self.start()
        self.assertNotIn("private identifier", str(logs.output))
        await self.change(state(value="0"))
        self.assertEqual(self.store.async_save_readings.await_count, 2)

    async def test_capped_and_cancelled(self):
        self.entry.options["initial_days"] = 999
        await self.start()
        self.assertEqual(self.history.call_count, 10)
        self.executor.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.start()

    def test_invalid_samples(self):
        restored = state()
        restored.attributes["restored"] = True
        for sample in (None, restored, state(value="unknown"), state(value="unavailable"),
                       state(value="nan"), state(value="101"), state(unit="mi"), state(ODO),
                       state(unit=None), state(ODO, "-1", "km")):
            self.assertIsNone(vehicle._reading(sample, {SOC: ("%",), ODO: ("mi", "km")}))
