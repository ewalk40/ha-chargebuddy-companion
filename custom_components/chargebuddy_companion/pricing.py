"""Local rate changes and time-weighted charger-side estimates."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import logging
from math import fsum, isfinite
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant, State
    from .storage import HistoryStore


@dataclass(frozen=True)
class Rate:
    at: datetime
    source: str
    currency: str
    value: float | None


@dataclass(frozen=True)
class Costs:
    currency: str
    count: int
    energy_kwh: float
    amount: float

    @property
    def per_session(self) -> float:
        return self.amount / self.count

    @property
    def per_kwh(self) -> float | None:
        return self.amount / self.energy_kwh if self.energy_kwh else None


class RateBook:
    def __init__(self, rates: list[Rate]) -> None:
        self.rates = sorted(rates, key=lambda r: r.at)
        self.times = [r.at for r in self.rates]

    def estimate(self, start: datetime, end: datetime, kwh: float) -> Costs | None:
        """Require a single currency and continuous coverage over [start, end)."""
        i = bisect_right(self.times, start) - 1
        if i < 0 or end <= start:
            return None
        currency = self.rates[i].currency
        pieces = []
        cursor = start
        while cursor < end:
            rate = self.rates[i]
            if rate.value is None or rate.currency != currency:
                return None
            i += 1
            stop = min(end, self.times[i]) if i < len(self.times) else end
            pieces.append(rate.value * ((stop - cursor) / (end - start)))
            cursor = stop
        return Costs(currency, 1, kwh, kwh * fsum(pieces))


def price(state: State | None, currency: str) -> float | None:
    if state is None or state.attributes.get("unit_of_measurement") != currency + "/kWh":
        return None
    try:
        value = float(state.state)
    except (ValueError, TypeError):
        return None
    return value if isfinite(value) else None


def _history(hass: HomeAssistant, current: Rate, start: datetime) -> list[Rate]:
    from homeassistant.components.recorder.history import get_significant_states

    states = get_significant_states(
        hass, start, current.at, entity_ids=[current.source],
        include_start_time_state=True, significant_changes_only=False,
    )
    return [
        Rate(s.last_updated, current.source, current.currency, price(s, current.currency))
        for s in states.get(current.source, []) if start <= s.last_updated < current.at
    ]


async def start_pricing(hass: HomeAssistant, entry: ConfigEntry, store: HistoryStore) -> None:
    options = entry.options
    source = options.get("price_entity")
    currency = options.get("currency", "")
    now = datetime.now(UTC)
    if not source:
        mode = "fixed" if "fixed_rate" in options else "off"
        await store.async_rates(Rate(now, mode, currency, options.get("fixed_rate")), [])
        return

    from homeassistant.core import callback
    from homeassistant.helpers.event import async_track_state_change_event

    current = Rate(now, source, currency, price(hass.states.get(source), currency))
    pending = []
    ready = False

    @callback
    def changed(event) -> None:
        rate = Rate(event.time_fired, source, currency, price(event.data["new_state"], currency))
        if ready:
            entry.async_create_task(hass, store.async_rates(rate, []), "Save electricity rate")
        else:
            pending.append(rate)

    entry.async_on_unload(async_track_state_change_event(hass, [source], changed))
    history = []
    if "recorder" in hass.config.components:
        try:
            from homeassistant.components.recorder import get_instance

            start = now - timedelta(days=min(30, options.get("initial_days", 30)))
            history = await get_instance(hass).async_add_executor_job(_history, hass, current, start)
        except Exception:
            logging.getLogger(__name__).warning("Price history unavailable. Using live readings")
    await store.async_rates(current, history)
    ready = True
    for rate in pending:
        await store.async_rates(rate, [])
