"""Offline platform and manual sync tests with temporary SQLite files."""
import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import importlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components import chargebuddy_companion as integration
from custom_components.chargebuddy_companion import emporia
from custom_components.chargebuddy_companion.sessions import parse_history
from custom_components.chargebuddy_companion.storage import VehicleReading


class Entity:
    async def async_added_to_hass(self):
        pass

    def async_on_remove(self, callback):
        self.remove = callback


class ButtonError(Exception):
    def __init__(self, translation_domain, translation_key, translation_placeholders=None):
        self.placeholders = translation_placeholders
        super().__init__(translation_key)


class UpgradeTests(unittest.IsolatedAsyncioTestCase):
    async def test_sensor_upgrade(self):
        entry = NS(entry_id="one", version=1, minor_version=1)
        hass = MagicMock()
        registry = MagicMock()
        registry.async_get_entity_id.side_effect = ["sensor.custom_time", "sensor.count"]
        registry.async_get.return_value = NS(config_entry_id="one", hidden_by=None, disabled_by=None)
        er = NS(async_get=lambda hass: registry, RegistryEntryHider=NS(INTEGRATION="integration"),
                RegistryEntryDisabler=NS(INTEGRATION="integration"))
        with patch.dict(sys.modules, {"homeassistant.helpers": NS(entity_registry=er)}):
            await integration.async_migrate_entry(hass, entry)
            entry.minor_version = 3
            await integration.async_migrate_entry(hass, entry)
        registry.async_update_entity.assert_called_once_with("sensor.custom_time", disabled_by="integration")
        registry.async_remove.assert_called_once_with("sensor.count")
        hass.config_entries.async_update_entry.assert_called_once_with(entry, minor_version=3)

    async def test_build_four_upgrade(self):
        for hidden, disabled in [("integration", None), ("integration", "user"), (None, None)]:
            entry = NS(entry_id="one", version=1, minor_version=2)
            registry = MagicMock()
            registry.async_get_entity_id.return_value = "sensor.seconds"
            registry.async_get.return_value = NS(config_entry_id="one", hidden_by=hidden, disabled_by=disabled)
            er = NS(async_get=lambda hass: registry, RegistryEntryHider=NS(INTEGRATION="integration"),
                    RegistryEntryDisabler=NS(INTEGRATION="integration"))
            with patch.dict(sys.modules, {"homeassistant.helpers": NS(entity_registry=er)}):
                await integration.async_migrate_entry(MagicMock(), entry)
            if hidden:
                registry.async_update_entity.assert_called_once_with(
                    "sensor.seconds", hidden_by=None, disabled_by=disabled or "integration")
            else:
                registry.async_update_entity.assert_not_called()
            registry.async_remove.assert_not_called()

    async def test_preserve_user_hidden_and_other_entry(self):
        entry = NS(entry_id="one", version=1, minor_version=1)
        registry = MagicMock()
        registry.async_get.side_effect = [NS(config_entry_id="one", hidden_by="user"),
                                          NS(config_entry_id="other", hidden_by=None)]
        er = NS(async_get=lambda hass: registry, RegistryEntryHider=NS(INTEGRATION="integration"))
        with patch.dict(sys.modules, {"homeassistant.helpers": NS(entity_registry=er)}):
            await integration.async_migrate_entry(MagicMock(), entry)
        registry.async_update_entity.assert_not_called()
        registry.async_remove.assert_not_called()


class SyncTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.hass = NS(config=NS(path=root.joinpath), async_add_executor_job=asyncio.to_thread,
                       config_entries=AsyncMock())
        self.entry = NS(
            data={"email": "", "password": "", "charger_id": "example-charger"},
            options={"automatic_sync": False}, entry_id="one", title="Garage",
            async_start_reauth=MagicMock(),
        )
        self.saved = {}
        state = NS(async_load=AsyncMock(side_effect=self.saved.copy),
                   async_save=AsyncMock(side_effect=self.saved.update))
        fake = {f"homeassistant.{key}": MagicMock() for key in (
            "const", "helpers.aiohttp_client", "helpers.entity_platform", "core", "config_entries",
        )}
        self.midnight = MagicMock()
        fake.update({
            "homeassistant.helpers.event": NS(async_track_time_change=self.midnight),
            "homeassistant.util": NS(dt=NS(as_local=lambda t: t)),
            "homeassistant.helpers.storage": NS(Store=lambda *args: state),
            "homeassistant.helpers.entity": NS(Entity=Entity),
            "homeassistant.helpers.device_registry": NS(DeviceInfo=dict),
            "homeassistant.components.sensor": NS(
                SensorEntity=type("Sensor", (Entity,), {}), SensorDeviceClass=MagicMock(),
                SensorEntityDescription=NS,
            ),
            "homeassistant.components.button": NS(ButtonEntity=type("Button", (Entity,), {})),
            "homeassistant.exceptions": NS(HomeAssistantError=ButtonError, ConfigEntryNotReady=RuntimeError),
        })
        self.enterContext(patch.dict(sys.modules, fake))
        fixture = Path(__file__).parent / "fixtures" / "sessions.json"
        self.events = parse_history(json.loads(fixture.read_text()), "example-charger")
        self.fetch = self.enterContext(patch.object(integration.EmporiaClient, "fetch_sessions"))
        self.fetch.return_value = self.events
        await self.load()

    async def load(self):
        await integration.async_setup_entry(self.hass, self.entry)
        self.coordinator = self.entry.runtime_data
        entities = []
        for name in ("sensor", "button"):
            platform = importlib.import_module(f"{integration.__name__}.{name}")
            await platform.async_setup_entry(self.hass, self.entry, entities.extend)
        self.button = entities.pop()
        self.button.hass = self.hass
        self.sensors = {s.entity_description.key: s for s in entities}
        for sensor in entities:
            sensor.async_write_ha_state = MagicMock()
            await sensor.async_added_to_hass()

    async def test_local_reports_rollover_and_unload(self):
        from datetime import timezone

        eastern = timezone(timedelta(hours=-5))
        self.enterContext(patch.object(sys.modules["homeassistant.util"].dt, "as_local",
                                       lambda t: t.astimezone(eastern)))
        self.enterContext(patch("custom_components.chargebuddy_companion.coordinator.datetime", Clock))
        self.enterContext(patch.object(Clock, "current", datetime(2027, 1, 1, 4, 59, tzinfo=UTC)))
        month = self.sensors["statistics_month"]
        self.assertIsNone(month.extra_state_attributes)
        await self.button.async_press()
        event = self.events[1]
        self.assertEqual(month.native_value, event.energy_kwh)
        attrs = json.loads(json.dumps(month.extra_state_attributes, allow_nan=False))
        self.assertEqual(attrs["period_start"], "2026-12-01T05:00:00+00:00")
        self.assertEqual(attrs["unpriced_count"], 1)
        self.assertEqual(attrs["duration_seconds"], event.duration_seconds)
        self.assertEqual(self.midnight.call_args.kwargs, dict(hour=0, minute=0, second=0))
        callback = self.midnight.call_args.args[1]
        Clock.current += timedelta(minutes=1)
        await callback(Clock.current)
        for key in ("week", "month", "year"):
            sensor = self.sensors["statistics_" + key]
            self.assertIsNone(sensor.native_value)
            self.assertEqual(sensor.extra_state_attributes["count"], 0)
        for key in ("last_30_days", "lifetime"):
            self.assertEqual(self.sensors["statistics_" + key].native_value, event.energy_kwh)
        await integration.async_unload_entry(self.hass, self.entry)
        self.midnight.return_value.assert_called_once_with()
        await self.load()
        self.assertEqual(self.sensors["statistics_lifetime"].native_value, event.energy_kwh)
        self.fetch.assert_awaited_once()

    async def test_report_failure_keeps_sync_and_history(self):
        with patch.object(self.coordinator, "async_statistics", side_effect=OSError), self.assertLogs(
            "custom_components.chargebuddy_companion.coordinator", level="WARNING"
        ):
            await self.button.async_press()
        self.assertIsNone(self.sensors["statistics_lifetime"].native_value)
        self.assertEqual(self.sensors["charging_history"].native_value, 1)
        self.assertIsNotNone(self.coordinator.last_success)

    async def test_card_history_cost_on_reload(self):
        await self.button.async_press()
        await integration.async_unload_entry(self.hass, self.entry)
        self.entry.options.update(fixed_rate=0.2, currency="USD")
        await self.load()
        event, = self.sensors["charging_history"].extra_state_attributes["events"]
        self.assertEqual(event["cost"], {"amount": event["energy_kwh"] * 0.2, "currency": "USD"})
        self.fetch.assert_awaited_once()

    async def test_startup_press_and_reload(self):
        self.assertEqual(len(self.sensors), 13)
        self.assertNotIn("total_sessions", self.sensors)
        self.assertFalse(self.sensors["last_charge_duration"].entity_description.entity_registry_enabled_default)
        self.assertTrue(all(s.native_value is None for s in self.sensors.values()))
        self.fetch.assert_not_awaited()
        await self.button.async_press()
        _, start, end = self.fetch.await_args.args
        self.assertEqual(end - start, timedelta(days=3))
        self.assertTrue(self.saved["initial_import_limited"])
        event = self.events[1]
        for key, value in {
            "last_charge_energy": event.energy_kwh, "last_charge_start": event.start,
            "last_charge_end": event.end, "last_charge_duration": event.duration_seconds,
            "last_charge": "36.30 kWh in 3h 44m 10s", "charging_history": 1, "charge_time": "3h 44m 10s",
        }.items():
            self.assertEqual(self.sensors[key].native_value, value)
        attrs = self.sensors["charging_history"].extra_state_attributes
        self.assertEqual(json.loads(json.dumps(attrs))["events"][0]["event_id"], event.event_id)
        last = self.sensors["last_sync"].native_value
        self.assertIsNotNone(last)
        self.sensors["last_sync"].async_write_ha_state.assert_called()
        old = self.coordinator
        await integration.async_unload_entry(self.hass, self.entry)
        self.assertFalse(old._listeners)
        self.entry.options["minimum_kwh"] = 0
        await self.load()
        self.assertEqual(self.sensors["charging_history"].native_value, 3)
        self.assertEqual(self.sensors["last_charge"].native_value, "0.60 kWh in 0h 29m 45s")
        self.assertEqual(self.sensors["last_sync"].native_value, last)
        with self.assertRaisesRegex(ButtonError, "cooldown") as error:
            await self.button.async_press()
        self.assertRegex(error.exception.placeholders["remaining"], r"^\d+m \d+s$")
        self.fetch.assert_awaited_once()

    async def test_optional_vehicle_entities(self):
        soc = {"soc_entity": "sensor.example_battery"}
        odo = {"odometer_entity": "sensor.example_distance"}
        for options, count in ((soc, 16), (odo, 16), (soc | odo, 19), ({}, 13)):
            await integration.async_unload_entry(self.hass, self.entry)
            self.entry.options = {"automatic_sync": False, **options}
            with patch.object(integration, "start_vehicle_collection"):
                await self.load()
            self.assertEqual(len(self.sensors), count)
            self.assertEqual("last_charge_start_soc" in self.sensors, bool(options.get("soc_entity")))
            self.assertEqual("distance_since_last_charge" in self.sensors, bool(options.get("odometer_entity")))
            self.assertEqual(len({s._attr_unique_id for s in self.sensors.values()}), count)
            self.assertTrue(all(s.native_value is None for s in self.sensors.values()))
        self.fetch.assert_not_awaited()

    async def test_vehicle_snapshot_and_history(self):
        await integration.async_unload_entry(self.hass, self.entry)
        soc, odo = "sensor.example_battery", "sensor.example_distance"
        self.entry.options.update(soc_entity=soc, odometer_entity=odo)
        with patch.object(integration, "start_vehicle_collection"):
            await self.load()
        start = datetime.now(UTC) - timedelta(hours=5)
        end = start + timedelta(hours=3)
        event = replace(self.events[1], start=start, end=end, plug_in=None, plug_out=None)
        older = replace(event, event_id="older", start=start - timedelta(days=1),
                        end=end - timedelta(days=1))
        self.fetch.return_value = [event, older]
        await self.button.async_press()
        self.assertIsNone(self.sensors["last_charge_start_soc"].native_value)
        history = self.sensors["charging_history"]
        self.assertNotIn("vehicle", history.extra_state_attributes["events"][0])
        store = self.coordinator._store
        await store.async_save_readings([
            VehicleReading(soc, start - timedelta(minutes=20), 63.5, "%"),
            VehicleReading(soc, end, 90, "%"),
            VehicleReading(odo, older.start, 100, "mi"),
            VehicleReading(odo, start, 125, "mi"),
            VehicleReading(odo, end + timedelta(minutes=10), 130, "mi"),
        ])
        await self.coordinator.async_refresh_vehicle()
        for key, expected in {
            "last_charge_start_soc": 63.5, "last_charge_end_soc": 90,
            "last_charge_soc_gained": 26.5, "last_charge_odometer": 125 * 1.609344,
            "distance_between_charges": 25 * 1.609344,
            "distance_since_last_charge": 5 * 1.609344,
        }.items():
            self.assertAlmostEqual(self.sensors[key].native_value, expected)
        from homeassistant.const import PERCENTAGE
        self.assertEqual(self.sensors["last_charge_soc_gained"].entity_description.native_unit_of_measurement,
                         PERCENTAGE)
        attrs = self.sensors["last_charge_start_soc"].extra_state_attributes
        self.assertEqual(attrs["match_quality"], "estimated")
        events = history.extra_state_attributes["events"]
        self.assertNotIn("sensor.example", json.dumps(events))
        self.assertEqual(events[0]["vehicle"], {
            "start_soc": 63.5, "start_soc_quality": "estimated",
            "end_soc": 90, "end_soc_quality": "close", "soc_gained_pp": 26.5,
            "odometer": 125, "odometer_quality": "close", "distance_unit": "mi",
            "distance_between": 25,
        })
        self.assertNotIn("start_soc", events[1]["vehicle"])
        await store.async_save_readings([VehicleReading(odo, end + timedelta(hours=1), 135, "mi")])
        await self.coordinator.async_refresh_vehicle()
        self.assertAlmostEqual(self.sensors["distance_since_last_charge"].native_value, 10 * 1.609344)
        self.assertEqual(events, history.extra_state_attributes["events"])
        self.fetch.assert_awaited_once()

    async def test_drive_scheduled_charge_and_restart(self):
        """Drive, charge, sync overlapping history and reload the actual SQLite file."""
        await integration.async_unload_entry(self.hass, self.entry)
        self.hass.config.components = set()
        self.hass.states = NS(get=lambda entity_id: None)
        self.entry.options.update(automatic_sync=True, initial_days=3,
                                  soc_entity="sensor.battery", odometer_entity="sensor.distance")
        tasks, cleanup, timers, listeners = [], [], {}, []

        def create(hass, coro, name):
            tasks.append(asyncio.create_task(coro))

        def track(hass, ids, action):
            listeners.append(action)
            return lambda: listeners.remove(action)

        def schedule(hass, action, when):
            timers[when] = action
            return lambda: timers.pop(when)

        async def emit(entity, at, value, unit):
            state = NS(entity_id=entity, last_changed=at, state=str(value),
                       attributes={"unit_of_measurement": unit})
            listeners[0](NS(data={"new_state": state, "old_state": None}))
            await asyncio.gather(*tasks)
            tasks.clear()

        async def unload():
            await integration.async_unload_entry(self.hass, self.entry)
            while cleanup:
                cleanup.pop()()
            self.assertFalse(listeners)
            self.assertFalse(timers)

        self.entry.async_on_unload = cleanup.append
        self.entry.async_create_task = self.entry.async_create_background_task = create
        self.enterContext(patch.dict(sys.modules, {
            "homeassistant.helpers.event": NS(async_track_state_change_event=track, async_track_time_change=self.midnight,
                                             async_track_point_in_utc_time=schedule),
            "homeassistant.util": NS(dt=NS(as_local=lambda t: t)),
        }))
        self.enterContext(patch.object(sys.modules["homeassistant.core"], "callback", lambda f: f))
        self.enterContext(patch("custom_components.chargebuddy_companion.coordinator.datetime", Clock))
        self.enterContext(patch("custom_components.chargebuddy_companion.storage.datetime", Clock))
        day = datetime(2026, 1, 2, tzinfo=UTC)
        hour = timedelta(hours=1)
        first = replace(self.events[1], start=day, end=day + 4 * hour, plug_in=None, plug_out=None)
        second = replace(first, event_id="second", start=day + 13 * hour, end=day + 17 * hour)
        self.fetch.return_value = [first]
        Clock.current = day + 6 * hour
        await self.load()

        async def fire():
            self.assertEqual(len(timers), 1)
            Clock.current, action = timers.popitem()
            await action(Clock.current)

        await emit("sensor.distance", day, 1000, "mi")
        await emit("sensor.battery", day, 55, "%")
        await emit("sensor.battery", first.end, 90, "%")
        await fire()
        await fire()
        self.assertEqual(Clock.current, day + 7 * hour)
        self.assertEqual(self.sensors["charging_history"].native_value, 1)
        self.assertIsNone(self.sensors["distance_since_last_charge"].native_value)
        Clock.current = day + 12 * hour
        await emit("sensor.distance", Clock.current, 1050, "mi")
        self.assertAlmostEqual(self.sensors["distance_since_last_charge"].native_value, 80.4672)
        Clock.current = second.start
        await emit("sensor.battery", Clock.current, 65, "%")
        Clock.current = second.end
        await emit("sensor.battery", Clock.current, 90, "%")
        self.assertEqual(self.fetch.await_count, 2)
        self.fetch.return_value = [second, first]
        await fire()
        self.assertEqual(Clock.current, day + 19 * hour)
        self.assertEqual(self.sensors["last_charge_soc_gained"].native_value, 25)
        self.assertAlmostEqual(self.sensors["distance_between_charges"].native_value, 80.4672)
        self.assertIsNone(self.sensors["distance_since_last_charge"].native_value)
        await emit("sensor.distance", Clock.current, 1051, "mi")
        self.assertAlmostEqual(self.sensors["distance_since_last_charge"].native_value, 1.609344)
        snapshot = self.coordinator.history
        self.assertEqual(snapshot.count, 2)
        self.assertEqual(snapshot.matches[1].gain, 35)
        await unload()
        await self.load()
        await asyncio.gather(*tasks)
        self.assertEqual(self.coordinator.history, snapshot)
        self.assertEqual(self.fetch.await_count, 3)
        self.assertEqual(len(listeners), 1)
        await unload()

    async def test_cached_data_after_failure(self):
        await self.button.async_press()
        last = self.coordinator.last_success
        self.saved.pop("next_allowed")
        await self.load()
        self.fetch.side_effect = emporia.EmporiaError("private response")
        with self.assertRaisesRegex(ButtonError, "invalid_response"):
            await self.button.async_press()
        self.assertEqual(self.coordinator.last_success, last)
        self.assertEqual(self.coordinator.history.latest, self.events[1])
        self.assertNotIn("private", str(self.saved))
        self.assertEqual(self.saved["status"], "invalid_response")

    async def test_rate_limit_survives_restart(self):
        self.fetch.side_effect = emporia.RateLimited("7200")
        with self.assertRaisesRegex(ButtonError, "rate_limited"):
            await self.button.async_press()
        await self.load()
        self.assertGreater(datetime.fromisoformat(self.saved["next_allowed"]),
                           datetime.now(UTC) + timedelta(minutes=119))
        with self.assertRaisesRegex(ButtonError, "cooldown"):
            await self.button.async_press()
        self.fetch.assert_awaited_once()

    async def test_concurrent_and_empty(self):
        started, finish = asyncio.Event(), asyncio.Event()

        async def delayed(*args):
            started.set()
            await finish.wait()
            return []

        self.fetch.side_effect = delayed
        task = asyncio.create_task(self.button.async_press())
        await asyncio.wait_for(started.wait(), 5)
        with self.assertRaisesRegex(ButtonError, "busy"):
            await self.button.async_press()
        finish.set()
        await task
        self.fetch.assert_awaited_once()
        self.assertEqual(self.sensors["charging_history"].native_value, 0)
        self.assertIsNone(self.sensors["last_charge"].native_value)
        self.assertIsNone(self.sensors["last_charge_energy"].native_value)

    async def test_reauth(self):
        self.fetch.side_effect = emporia.AuthenticationError()
        with self.assertRaisesRegex(ButtonError, "invalid_auth"):
            await self.button.async_press()
        self.entry.async_start_reauth.assert_called_once_with(self.hass)

    async def test_failed_guard_write_prevents_request(self):
        self.coordinator._state.async_save.side_effect = OSError()
        with self.assertRaisesRegex(ButtonError, "storage_error"):
            await self.button.async_press()
        self.fetch.assert_not_awaited()
        self.assertEqual(self.sensors["last_sync"].extra_state_attributes["status"], "storage_error")


    async def test_failed_completion_save_preserves_previous_success(self):
        await self.button.async_press()
        last = self.coordinator.last_success
        self.saved.pop("next_allowed")
        await self.load()
        self.coordinator._state.async_save.side_effect = [None, OSError("private path")]
        with self.assertRaisesRegex(ButtonError, "storage_error"):
            await self.button.async_press()
        self.assertEqual(self.coordinator.last_success, last)
        self.assertEqual(self.coordinator.status["last_success"], last.isoformat())
        self.assertEqual(self.coordinator.status["status"], "storage_error")

    async def test_corrupt_cooldown_does_not_trigger_cloud_request(self):
        self.saved.update(status="rate_limited", next_allowed="not-a-date")
        with self.assertRaisesRegex(RuntimeError, "sync state"):
            await self.load()
        self.fetch.assert_not_called()

    async def test_private_keys_never_published(self):
        self.saved.update(status="interrupted", password="private", unexpected="private")
        await self.load()
        self.assertNotIn("private", str(self.sensors["last_sync"].extra_state_attributes))


class Clock(datetime):
    current = datetime(2026, 12, 12, 11, tzinfo=UTC)

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz)


class TimerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from datetime import timezone
        from custom_components.chargebuddy_companion.coordinator import ChargeCoordinator

        self.timers = {}
        self.saved = {}
        self.hass = object()
        self.entry = NS(data={"charger_id": "example"}, options={"initial_days": 3}, async_start_reauth=MagicMock())
        self.client = NS(fetch_sessions=AsyncMock(return_value=[]))
        self.store = NS(async_history=AsyncMock(), async_upsert=AsyncMock())
        state = NS(async_load=AsyncMock(side_effect=self.saved.copy),
                   async_save=AsyncMock(side_effect=self.saved.update))
        self.make = lambda: ChargeCoordinator(self.entry, self.client, self.store, state)
        eastern = timezone(timedelta(hours=-5))
        self.enterContext(patch.dict(sys.modules, {
            "homeassistant.helpers.event": NS(async_track_point_in_utc_time=self.track),
            "homeassistant.exceptions": NS(HomeAssistantError=ButtonError),
            "homeassistant.util": NS(dt=NS(as_local=lambda t: t.astimezone(eastern))),
        }))
        self.enterContext(patch("custom_components.chargebuddy_companion.coordinator.datetime", Clock))
        Clock.current = datetime(2026, 12, 12, 11, tzinfo=UTC)

    def track(self, hass, action, when):
        self.assertFalse(self.timers)
        self.timers[when] = action
        return lambda: self.timers.pop(when)

    async def start(self):
        self.coordinator = self.make()
        await self.coordinator.async_load()
        self.coordinator.start_schedule(self.hass)
        self.coordinator.start_schedule(self.hass)

    async def fire(self, expected):
        self.assertEqual(list(self.timers), [expected])
        Clock.current = expected
        action = self.timers.pop(expected)
        await action(expected)
        await action(expected)  # stale queued callback

    async def test_bootstrap_then_two_local_slots(self):
        await self.start()
        self.client.fetch_sessions.assert_not_awaited()
        await self.fire(Clock.current + timedelta(seconds=5))
        await self.fire(datetime(2026, 12, 12, 12, tzinfo=UTC))
        await self.fire(datetime(2026, 12, 13, 0, tzinfo=UTC))
        self.assertEqual(self.client.fetch_sessions.await_count, 3)
        await self.coordinator.async_close()
        self.assertFalse(self.timers)

    async def test_reload_and_disable(self):
        await self.start()
        await self.fire(Clock.current + timedelta(seconds=5))
        stale = next(iter(self.timers.values()))
        await self.coordinator.async_close()
        self.entry.options = {"first_enabled": False, "second_time": "17:15:00", "initial_days": 3}
        await self.start()
        await stale(Clock.current)
        await self.fire(datetime(2026, 12, 12, 22, 15, tzinfo=UTC))
        await self.coordinator.async_close()
        self.entry.options = {"automatic_sync": False}
        await self.start()
        self.assertFalse(self.timers)
        self.assertEqual(self.client.fetch_sessions.await_count, 2)

    async def test_catchup_once_and_respect_backoff(self):
        old = (Clock.current - timedelta(days=5)).isoformat()
        allowed = Clock.current + timedelta(minutes=20)
        self.saved.update(status="rate_limited", last_attempt=old, last_success=old,
                          next_allowed=allowed.isoformat())
        await self.start()
        await self.fire(allowed)
        self.assertTrue(self.saved["history_gap"])
        await self.coordinator.async_close()
        await self.start()
        self.assertEqual(list(self.timers), [datetime(2026, 12, 12, 12, tzinfo=UTC)])
        self.client.fetch_sessions.assert_awaited_once()

    async def test_coincident_slots_and_manual_cooldown(self):
        self.entry.options = {"second_time": "07:00", "initial_days": 3}
        self.saved.update(status="success", last_attempt=Clock.current.isoformat(),
                          last_success=Clock.current.isoformat())
        await self.start()
        Clock.current = datetime(2026, 12, 12, 11, 59, tzinfo=UTC)
        await self.coordinator.async_sync()
        await self.fire(datetime(2026, 12, 12, 12, tzinfo=UTC))
        self.client.fetch_sessions.assert_awaited_once()
        await self.fire(datetime(2026, 12, 13, 12, tzinfo=UTC))
        self.assertEqual(self.client.fetch_sessions.await_count, 2)

    async def test_failed_bootstrap_does_not_repeat_on_restart(self):
        self.client.fetch_sessions.side_effect = emporia.AuthenticationError()
        await self.start()
        await self.fire(Clock.current + timedelta(seconds=5))
        self.entry.async_start_reauth.assert_called_once_with(self.hass)
        self.assertEqual(self.saved["status"], "invalid_auth")
        await self.coordinator.async_close()
        await self.start()
        self.assertEqual(list(self.timers), [datetime(2026, 12, 12, 12, tzinfo=UTC)])
        self.client.fetch_sessions.assert_awaited_once()

    async def test_persistent_bounded_backoff_and_reset(self):
        self.entry.options = {"automatic_sync": False, "cooldown_minutes": 1}
        self.client.fetch_sessions.side_effect = emporia.ConnectionFailure()
        for minutes in (15, 30, 60, 120, 240, 240):
            await self.start()
            with self.assertRaisesRegex(integration.coordinator.SyncError, "cannot_connect"):
                await self.coordinator.async_sync()
            self.assertEqual(datetime.fromisoformat(self.saved["next_allowed"]),
                             Clock.current + timedelta(minutes=minutes))
            await self.coordinator.async_close()
            Clock.current += timedelta(minutes=minutes)
        self.client.fetch_sessions.side_effect = None
        await self.start()
        await self.coordinator.async_sync()
        self.assertEqual(self.saved["transient_failures"], 0)
        self.assertEqual(datetime.fromisoformat(self.saved["next_allowed"]),
                         Clock.current + timedelta(minutes=1))

    async def test_rescheduled_during_cooldown(self):
        Clock.current = datetime(2026, 12, 13, 16, 38, tzinfo=UTC)
        self.entry.options.update(second_time="11:40:00")
        allowed = Clock.current.replace(minute=48, second=11)
        self.saved.update(status="success", next_allowed=allowed.isoformat(),
                          last_attempt=Clock.current.replace(minute=33).isoformat())
        await self.start()
        await self.fire(allowed)
        self.client.fetch_sessions.assert_awaited_once()

    async def test_thirty_days_resume_and_stop(self):
        self.entry.options.update(initial_days=30, automatic_sync=False)
        anchor = Clock.current
        await self.start()
        await self.coordinator.async_sync()
        self.client.fetch_sessions.assert_awaited_once()
        cursor = anchor - timedelta(days=3)
        for _ in range(9):
            await self.coordinator.async_close()
            Clock.current += timedelta(hours=12)
            await self.start()
            await self.coordinator.async_sync()
            self.assertEqual(self.client.fetch_sessions.await_args.args,
                             ("example", cursor - timedelta(days=3), cursor))
            cursor -= timedelta(days=3)
        self.assertEqual(cursor, anchor - timedelta(days=30))
        self.assertFalse(self.saved["backfill_pending"])
        Clock.current += timedelta(hours=12)
        await self.coordinator.async_sync()
        self.assertEqual(self.client.fetch_sessions.await_count, 20)

    async def test_upgrade_and_partial_backfill(self):
        self.entry.options.update(initial_days=8, automatic_sync=False)
        self.saved.update(status="success", last_success=Clock.current.isoformat(),
                          initial_import_limited=True)
        await self.start()
        self.client.fetch_sessions.side_effect = [[], emporia.EmporiaError()]
        with self.assertRaisesRegex(integration.coordinator.SyncError, "invalid_response"):
            await self.coordinator.async_sync()
        self.store.async_upsert.assert_not_awaited()
        self.assertTrue(self.saved["backfill_paused"])
        self.assertTrue(self.saved["backfill_pending"])
        self.assertEqual(self.saved["history_cursor"], (Clock.current - timedelta(days=3)).isoformat())
        self.client.fetch_sessions.side_effect = None
        Clock.current += timedelta(days=1)
        await self.coordinator.async_sync()
        self.assertEqual(self.client.fetch_sessions.await_count, 3)
