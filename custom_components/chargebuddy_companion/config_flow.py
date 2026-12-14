"""Set up one Emporia EV charger per config entry."""

from collections.abc import Mapping
from math import isfinite
from time import monotonic
from typing import Any

import probatio
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DEFAULT_OPTIONS, DOMAIN
from .emporia import (
    AuthenticationError,
    Charger,
    ConnectionFailure,
    EmporiaClient,
    EmporiaError,
    RateLimited,
)


def _credentials(email: str) -> probatio.Schema:
    return probatio.Schema({
        probatio.Required("email", default=email): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.EMAIL)
        ),
        probatio.Required("password"): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
    })


VEHICLE_FIELDS = ("odometer_entity", "soc_entity")


def _preferences(values: Mapping[str, Any]) -> probatio.Schema:
    fields = {}
    for key, default in DEFAULT_OPTIONS.items():
        field = probatio.Required(key, default=values.get(key, default))
        if isinstance(default, bool):
            fields[field] = selector.BooleanSelector()
        elif isinstance(default, str):
            fields[field] = selector.TimeSelector()
        else:
            energy = key == "minimum_kwh"
            fields[field] = selector.NumberSelector(selector.NumberSelectorConfig(
                min=0 if energy else 1,
                step="any" if energy else 1,
                mode=selector.NumberSelectorMode.BOX,
                unit_of_measurement="kWh" if energy else "min" if key == "cooldown_minutes" else "d",
            ))
    for key in VEHICLE_FIELDS:
        description = {"suggested_value": values[key]} if values.get(key) else {}
        fields[probatio.Optional(key, description=description)] = selector.EntitySelector(
            selector.EntitySelectorConfig(filter=selector.EntityFilterSelectorConfig(domain="sensor"))
        )
    return probatio.Schema(fields)


def _duplicate_sensor(values: dict) -> bool:
    return bool(values.get("odometer_entity")) and values["odometer_entity"] == values.get("soc_entity")


def _errors(values: dict | None) -> dict[str, str]:
    if values is None:
        return {}
    if _duplicate_sensor(values):
        return {"soc_entity": "duplicate_sensor"}
    return {"base": "invalid_options"}


def _options(values: dict[str, Any]) -> dict[str, Any] | None:
    options = dict(values)
    for key in VEHICLE_FIELDS:
        if not options.get(key):
            options.pop(key, None)
    if _duplicate_sensor(options):
        return None
    energy = options["minimum_kwh"]
    if not isfinite(energy) or energy < 0:
        return None
    for key in ("initial_days", "lookback_days", "cooldown_minutes"):
        value = options[key]
        if not isfinite(value) or value < 1 or int(value) != value:
            return None
        options[key] = int(value)
    return options


class ChargeBuddyFlow(ConfigFlow, domain=DOMAIN):
    """Validate credentials and select a charger from one discovery response."""

    VERSION = 1
    MINOR_VERSION = 3
    _blocked_until = 0.0
    _credentials_data: dict[str, str]
    _choices: dict[str, Charger]
    _selected: Charger

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        return ChargeBuddyOptions()

    async def async_step_user(self, user_input: dict | None = None) -> ConfigFlowResult:
        return await self._login("user", user_input)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict | None = None) -> ConfigFlowResult:
        return await self._login("reauth_confirm", user_input)

    async def _login(self, step: str, values: dict | None) -> ConfigFlowResult:
        entry = self._get_reauth_entry() if step == "reauth_confirm" else None
        email = entry.data["email"] if entry else ""
        errors = {}
        if values is not None:
            email = values["email"].strip()
            password = values["password"]
            if not email or not password:
                errors["base"] = "invalid_auth"
            elif monotonic() < self._blocked_until:
                errors["base"] = "rate_limited"
            else:
                client = EmporiaClient(async_get_clientsession(self.hass), email, password)
                try:
                    chargers = await client.discover_chargers()
                except RateLimited as err:
                    self._blocked_until = monotonic() + err.retry_after
                    errors["base"] = "rate_limited"
                except AuthenticationError:
                    errors["base"] = "invalid_auth"
                except ConnectionFailure:
                    errors["base"] = "cannot_connect"
                except EmporiaError:
                    errors["base"] = "invalid_response"
                else:
                    credentials = {"email": email, "password": password}
                    if entry:
                        if not any(c.device_id == entry.data["charger_id"] for c in chargers):
                            errors["base"] = "missing_charger"
                        else:
                            await self.async_set_unique_id(entry.data["charger_id"])
                            self._abort_if_unique_id_mismatch()
                            return self.async_update_reload_and_abort(entry, data_updates=credentials)
                    elif not chargers:
                        errors["base"] = "no_chargers"
                    else:
                        self._credentials_data = credentials
                        self._choices = {str(i): c for i, c in enumerate(chargers)}
                        return await self.async_step_charger()
        return self.async_show_form(step_id=step, data_schema=_credentials(email), errors=errors)

    async def async_step_charger(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None and user_input["charger"] in self._choices:
            self._selected = self._choices[user_input["charger"]]
            await self.async_set_unique_id(self._selected.device_id)
            self._abort_if_unique_id_configured()
            return await self.async_step_preferences()
        names = [charger.name for charger in self._choices.values()]
        choices = [
            {"value": key, "label": c.name if names.count(c.name) == 1 else f"{c.name} ({int(key)+1})"}
            for key, c in self._choices.items()
        ]
        return self.async_show_form(
            step_id="charger",
            data_schema=probatio.Schema({
                probatio.Required("charger"): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=choices)
                ),
            }),
        )

    async def async_step_preferences(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None and (options := _options(user_input)):
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=self._selected.name,
                data={**self._credentials_data, "charger_id": self._selected.device_id},
                options=options,
            )
        return self.async_show_form(
            step_id="preferences", data_schema=_preferences(user_input or {}),
            errors=_errors(user_input),
        )


class ChargeBuddyOptions(OptionsFlowWithReload):
    """Edit preferences without requesting credentials or discovery."""

    async def async_step_init(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None and (options := _options(user_input)):
            return self.async_create_entry(data=options)
        return self.async_show_form(
            step_id="init", data_schema=_preferences(user_input or self.config_entry.options),
            errors=_errors(user_input),
        )
