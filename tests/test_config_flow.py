"""Exercise flow decisions offline with stand-ins for Home Assistant."""

import importlib
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.chargebuddy_companion import emporia
from custom_components.chargebuddy_companion.const import DEFAULT_OPTIONS


class Flow:
    def __init_subclass__(cls, **kwargs):
        pass

    def __init__(self):
        self.hass = object()
        self.async_set_unique_id = AsyncMock()
        self._abort_if_unique_id_configured = MagicMock()
        self._abort_if_unique_id_mismatch = MagicMock()
        self.async_update_reload_and_abort = MagicMock()

    def async_show_form(self, **kwargs):
        return kwargs

    def async_create_entry(self, **kwargs):
        return kwargs


def load_flow():
    entries = SimpleNamespace(
        ConfigEntry=object, ConfigFlow=Flow, ConfigFlowResult=dict, OptionsFlowWithReload=Flow
    )
    schema = SimpleNamespace(Schema=dict, Optional=MagicMock(side_effect=lambda key, **kwargs: key),
                             Required=lambda key, **kwargs: key)
    helpers = MagicMock()
    helpers.selector.SelectSelectorConfig = lambda **kwargs: kwargs
    helpers.selector.SelectSelector = lambda config: config
    modules = {
        "probatio": schema,
        "homeassistant": MagicMock(),
        "homeassistant.config_entries": entries,
        "homeassistant.core": SimpleNamespace(callback=lambda fn: fn),
        "homeassistant.helpers": helpers,
        "homeassistant.helpers.aiohttp_client": MagicMock(),
    }
    with patch.dict(sys.modules, modules):
        return importlib.import_module("custom_components.chargebuddy_companion.config_flow")


flows = load_flow()


class FlowTests(unittest.IsolatedAsyncioTestCase):
    def test_detection(self):
        values = dict(DEFAULT_OPTIONS, detect_away=True)
        self.assertIsNone(flows._options(values))
        values.update(soc_entity="sensor.soc")
        self.assertTrue(flows._options(values)["detect_away"])
        self.assertIsNone(flows._options(dict(values, charging_entity="sensor.soc")))
        self.assertNotIn("charging_entity", flows._options(dict(
            values, detect_away=False, charging_entity="binary_sensor.charging"
        )))

    def test_profile(self):
        values = dict(DEFAULT_OPTIONS, vehicle_name=" EV ", capacity_kwh=72.5)
        self.assertEqual(flows._options(values)["vehicle_name"], "EV")
        for invalid in [0, -1, float("inf"), float("nan")]:
            self.assertIsNone(flows._options(dict(values, capacity_kwh=invalid)))

    def test_pricing(self):
        values = dict(DEFAULT_OPTIONS, currency=" usd ", fixed_rate=0)
        self.assertEqual(flows._options(values)["currency"], "USD")
        self.assertIsNone(flows._options(dict(values, currency="$")))
        self.assertIsNone(flows._options(dict(values, price_entity="sensor.rate")))
        self.assertIsNone(flows._options(dict(values, fixed_rate=float("nan"))))
        self.assertEqual(flows._options(dict(DEFAULT_OPTIONS, currency="USD")), DEFAULT_OPTIONS)

    def setUp(self):
        self.flow = flows.ChargeBuddyFlow()
        self.login = {"email": "user@example.invalid", "password": "dummy"}
        self.client = self.enterContext(patch.object(flows, "EmporiaClient", autospec=True))
        self.discover = self.client.return_value.discover_chargers
        self.discover.return_value = [
            emporia.Charger("opaque-one", "Garage"), emporia.Charger("opaque-two", "Garage")
        ]
        self.entry = SimpleNamespace(
            data={**self.login, "charger_id": "opaque-two"}, options=DEFAULT_OPTIONS
        )
        self.flow._get_reauth_entry = lambda: self.entry

    async def test_setup(self):
        self.assertEqual((await self.flow.async_step_user())["step_id"], "user")
        self.client.assert_not_called()
        selection = await self.flow.async_step_user(self.login)
        self.assertNotIn("opaque", str(selection))
        self.assertNotIn("dummy", str(selection))
        choices = selection["data_schema"]["charger"]["options"]
        self.assertNotEqual(choices[0]["label"], choices[1]["label"])
        form = await self.flow.async_step_charger({"charger": "1"})
        self.assertEqual(set(form["data_schema"]), set(DEFAULT_OPTIONS) | {"odometer_entity", "soc_entity", "price_entity", "fixed_rate", "currency", "vehicle_name", "capacity_kwh", "detect_away", "charging_entity"})
        self.flow.async_set_unique_id.assert_awaited_once_with("opaque-two")
        result = await self.flow.async_step_preferences(DEFAULT_OPTIONS)
        self.assertEqual(result["data"], self.entry.data)
        self.assertEqual(result["options"], DEFAULT_OPTIONS)
        self.assertEqual(result["title"], "Garage")
        self.discover.assert_awaited_once()

    async def test_vehicle_options(self):
        flow = self.flow.async_get_options_flow(self.entry)
        flow.config_entry = self.entry
        both = {"odometer_entity": "sensor.distance", "soc_entity": "sensor.battery"}
        for selection in (both, {"odometer_entity": "sensor.distance"},
                          {"soc_entity": "sensor.battery"}, {}):
            result = await flow.async_step_init(DEFAULT_OPTIONS | selection)
            self.assertEqual(result["data"], DEFAULT_OPTIONS | selection)
            self.entry.options = result["data"]
            await flow.async_step_init()
            for key, value in selection.items():
                flows.probatio.Optional.assert_any_call(key, description={"suggested_value": value})
        bad = DEFAULT_OPTIONS | both | {"soc_entity": "sensor.distance"}
        self.assertEqual((await flow.async_step_init(bad))["errors"], {"soc_entity": "duplicate_sensor"})
        self.client.assert_not_called()

    async def test_duplicate_guard(self):
        await self.flow.async_step_user(self.login)
        self.flow._abort_if_unique_id_configured.side_effect = RuntimeError("duplicate")
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            await self.flow.async_step_charger({"charger": "0"})
        self.flow.async_set_unique_id.assert_awaited_once_with("opaque-one")

    async def test_auth_errors(self):
        for error, expected in [
            (emporia.AuthenticationError(), "invalid_auth"),
            (emporia.ConnectionFailure(), "cannot_connect"),
            (emporia.EmporiaError(), "invalid_response"),
            (emporia.RateLimited("120"), "rate_limited"),
        ]:
            self.discover.side_effect = error
            form = await self.flow.async_step_user(self.login)
            self.assertEqual(form["errors"]["base"], expected)
        await self.flow.async_step_user(self.login)
        self.assertEqual(self.discover.await_count, 4)

    async def test_no_chargers(self):
        self.discover.return_value = []
        form = await self.flow.async_step_user(self.login)
        self.assertEqual(form["errors"]["base"], "no_chargers")

    async def test_reauth(self):
        form = await self.flow.async_step_reauth(self.entry.data)
        self.assertEqual(form["step_id"], "reauth_confirm")
        self.assertNotIn("dummy", str(form))
        updated = dict(self.login, password="replacement")
        self.discover.return_value = [emporia.Charger("other", "Garage")]
        form = await self.flow.async_step_reauth_confirm(updated)
        self.assertEqual(form["errors"]["base"], "missing_charger")
        self.flow.async_update_reload_and_abort.assert_not_called()
        self.discover.return_value = [emporia.Charger("opaque-two", "Renamed")]
        await self.flow.async_step_reauth_confirm(updated)
        self.flow._abort_if_unique_id_mismatch.assert_called_once()
        self.flow.async_update_reload_and_abort.assert_called_once_with(
            self.entry, data_updates=updated
        )

    async def test_edit_options_offline(self):
        flow = self.flow.async_get_options_flow(self.entry)
        flow.config_entry = self.entry
        form = await flow.async_step_init()
        self.assertEqual(set(form["data_schema"]), set(DEFAULT_OPTIONS) | {"odometer_entity", "soc_entity", "price_entity", "fixed_rate", "currency", "vehicle_name", "capacity_kwh", "detect_away", "charging_entity"})
        for bad in ({"minimum_minutes": -1}, {"minimum_kw": float("nan")}, {"minimum_kwh": -1}, {"initial_days": 1.2}, {"cooldown_minutes": 0}):
            form = await flow.async_step_init(DEFAULT_OPTIONS | bad)
            self.assertEqual(form["errors"]["base"], "invalid_options")
        options = dict(DEFAULT_OPTIONS, automatic_sync=False, first_enabled=False,
                       second_time="21:30:00", minimum_kwh=0)
        self.assertEqual((await flow.async_step_init(options))["data"], options)
        self.client.assert_not_called()
