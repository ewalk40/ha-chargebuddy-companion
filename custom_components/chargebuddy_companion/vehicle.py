"""Collect only the vehicle sensors selected for this charger."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
import logging
import sqlite3
from typing import TYPE_CHECKING

from .away import ChargingSignal
from .const import DEFAULT_OPTIONS
from .storage import HistoryStore, VehicleGap, VehicleReading

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import Event, HomeAssistant, State

_LOGGER = logging.getLogger(__name__)


def _reading(state: State | None, sources: dict[str, tuple[str, ...]]) -> VehicleReading | None:
    if state is None or state.attributes.get("restored"):
        return None
    unit = state.attributes.get("unit_of_measurement")
    if unit not in sources.get(state.entity_id, ()):
        return None
    try:
        return VehicleReading(state.entity_id, state.last_changed, float(state.state), unit)
    except (TypeError, ValueError, OverflowError):
        return None


def _observation(
    state: State | None, sources: dict[str, tuple[str, ...]]
) -> VehicleReading | VehicleGap | ChargingSignal | None:
    if state is None or state.entity_id not in sources:
        return None
    if sources[state.entity_id] == ("charging",):
        if not state.attributes.get("restored") and state.state.lower() in ("on", "charging"):
            return ChargingSignal(state.entity_id, state.last_changed)
        return None
    return _reading(state, sources) or VehicleGap(state.entity_id, state.last_changed)


def _history(
    hass: HomeAssistant, sources: dict[str, tuple[str, ...]], start: datetime, end: datetime
) -> list[VehicleReading | VehicleGap | ChargingSignal]:
    """Read actual changes only. Recorder can otherwise synthesize a window-start state."""
    from homeassistant.components.recorder.history import get_significant_states

    history = get_significant_states(
        hass, start, end, entity_ids=list(sources), include_start_time_state=False
    )
    return [
        reading for states in history.values() for state in states
        if (reading := _observation(state, sources)) is not None
    ]


Refresh = Callable[[], Awaitable[None]]


async def _save(
    store: HistoryStore, readings: list[VehicleReading | VehicleGap | ChargingSignal], refresh: Refresh | None,
) -> bool:
    try:
        await store.async_save_readings(readings)
        if refresh and readings:
            await refresh()
    except (sqlite3.Error, OSError):
        _LOGGER.warning("Could not save vehicle readings to local storage")
        return False
    return True


async def _recover(
    hass: HomeAssistant, store: HistoryStore, sources: dict[str, tuple[str, ...]],
    days: int, end: datetime, refresh: Refresh | None,
) -> None:
    if "recorder" not in hass.config.components:
        return
    oldest = end - timedelta(days=days)
    try:
        from homeassistant.components.recorder import get_instance

        recorder = get_instance(hass)
        while end > oldest:
            start = max(oldest, end - timedelta(days=3))
            readings = await recorder.async_add_executor_job(_history, hass, sources, start, end)
            if not await _save(store, readings, refresh):
                return
            end = start
    except Exception:
        # Recorder is optional. Its errors can include SQL parameters and vehicle IDs.
        _LOGGER.warning("Vehicle history recovery stopped. Live collection remains active")


def start_vehicle_collection(
    hass: HomeAssistant, entry: ConfigEntry, store: HistoryStore, refresh: Refresh | None = None,
) -> None:
    """Subscribe before reading current values so startup cannot miss a change."""
    sources = {
        entity_id: units
        for key, units in (("odometer_entity", ("mi", "km")), ("soc_entity", ("%",)))
        if (entity_id := entry.options.get(key))
    }
    if entry.options.get("detect_away") and (entity := entry.options.get("charging_entity")):
        sources[entity] = ("charging",)
    if not sources:
        return

    from homeassistant.core import callback
    from homeassistant.helpers.event import async_track_state_change_event

    @callback
    def changed(event: Event) -> None:
        state = event.data["new_state"]
        old = event.data["old_state"]
        if state is None:
            if old is None:
                return
            reading = VehicleGap(old.entity_id, event.time_fired)
        elif old is not None and old.last_changed == state.last_changed:
            return
        else:
            reading = _observation(state, sources)
        if reading:
            entry.async_create_task(hass, _save(store, [reading], refresh), "Save vehicle reading")

    entry.async_on_unload(async_track_state_change_event(hass, list(sources), changed))
    end = datetime.now(UTC)
    current = [
        reading for entity_id in sources
        if (reading := _observation(hass.states.get(entity_id), sources)) is not None
    ]
    if current:
        entry.async_create_task(hass, _save(store, current, refresh), "Save current vehicle readings")
    days = min(30, entry.options.get("initial_days", DEFAULT_OPTIONS["initial_days"]))
    entry.async_create_background_task(
        hass, _recover(hass, store, sources, days, end, refresh), "Recover vehicle history"
    )
