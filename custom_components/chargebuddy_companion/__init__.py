"""ChargeBuddy Companion integration."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from .const import DOMAIN
from .coordinator import ChargeCoordinator
from .emporia import EmporiaClient
from .pricing import start_pricing
from .storage import HistoryStore
from .vehicle import start_vehicle_collection

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Retire the duplicate count and make the seconds sensor opt-in once."""
    if entry.version != 1 or entry.minor_version >= 3:
        return
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    for key in ("last_charge_duration", "total_sessions"):
        if key == "total_sessions" and entry.minor_version >= 2:
            continue
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        if entity_id is None:
            continue
        record = registry.async_get(entity_id)
        if record is None or record.config_entry_id != entry.entry_id:
            continue
        if key == "total_sessions":
            registry.async_remove(entity_id)
        elif record.hidden_by == er.RegistryEntryHider.INTEGRATION:
            # Clear our old visibility flag so enabling the sensor makes it visible.
            registry.async_update_entity(
                entity_id, hidden_by=None,
                disabled_by=record.disabled_by or er.RegistryEntryDisabler.INTEGRATION,
            )
        elif entry.minor_version < 2 and record.hidden_by is None and record.disabled_by is None:
            registry.async_update_entity(entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION)
    hass.config_entries.async_update_entry(entry, minor_version=3)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Set up an entry."""
    from homeassistant.const import Platform
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from homeassistant.helpers.storage import Store

    client = EmporiaClient(
        async_get_clientsession(hass), entry.data["email"], entry.data["password"]
    )
    store = HistoryStore(hass, entry.entry_id)
    coordinator = ChargeCoordinator(
        entry, client, store,
        Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.sync"),
    )
    try:
        await start_pricing(hass, entry, store)
        await coordinator.async_load()
    except (sqlite3.Error, OSError, ValueError, TypeError, RuntimeError):
        from homeassistant.exceptions import ConfigEntryNotReady

        raise ConfigEntryNotReady("Unable to load local charging history or sync state") from None
    entry.runtime_data = coordinator
    await coordinator.async_start_reports(hass)
    try:
        await hass.config_entries.async_forward_entry_setups(entry, [Platform.SENSOR, Platform.BUTTON])
    except BaseException:
        await coordinator.async_close()
        raise
    coordinator.start_schedule(hass)
    start_vehicle_collection(hass, entry, store, coordinator.async_refresh_vehicle)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Unload an entry."""
    from homeassistant.const import Platform

    await hass.config_entries.async_unload_platforms_or_raise(entry, [Platform.SENSOR, Platform.BUTTON])
    await entry.runtime_data.async_close()
