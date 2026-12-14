"""Publish local history and serialize scheduled and manual imports."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from math import ceil
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
import sqlite3
from typing import TYPE_CHECKING

from .const import DEFAULT_OPTIONS
from .emporia import AuthenticationError, ConnectionFailure, EmporiaClient, EmporiaError, RateLimited
from .efficiency import Profile
from .statistics import Period, Statistics
from .storage import History, HistoryStore
from .schedule import enabled_times, surrounding_slots
from .sessions import ChargeEvent

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.storage import Store


class SyncError(Exception):
    """A safe translation key for a refused or unsuccessful sync."""


_STATUS_KEYS = {
    "status", "last_attempt", "last_success", "next_allowed", "window_days",
    "window_limited", "initial_import_limited", "history_gap", "schedule",
    "transient_failures", "history_target", "history_cursor", "backfill_pending",
    "backfill_paused", "requested_days",
}


class ChargeCoordinator:
    def __init__(self, entry: ConfigEntry, client: EmporiaClient, store: HistoryStore, state: Store):
        self.entry = entry
        self._client = client
        self._store = store
        self._state = state
        self._options = {**DEFAULT_OPTIONS, **entry.options}
        self._charger = entry.data["charger_id"]
        self._sync_lock = asyncio.Lock()
        self._lock = asyncio.Lock()
        self._closed = False
        self._cancel: Callable[[], None] | None = None
        self._times = enabled_times(self._options)
        self._listeners: set[Callable[[], None]] = set()
        self.reports: dict[Period, Statistics] = {}
        self._cancel_midnight: Callable[[], None] | None = None
        self.history = History(0, ())
        self.status = {"status": "never_synced"}
        self.last_success: datetime | None = None

    async def async_statistics(self, period: Period, local_now: datetime) -> Statistics:
        """Read local statistics with the configured vehicle and threshold."""
        return await self._store.async_statistics(
            self._charger, period, local_now, minimum_kwh=self._options["minimum_kwh"],
            minimum_minutes=self._options["minimum_minutes"],
            minimum_kw=self._options["minimum_kw"],
            profile=Profile(self._options.get("vehicle_name"), self._options.get("capacity_kwh"),
                            self._options.get("soc_entity"), self._options.get("odometer_entity"),
                            self._options.get("detect_away", False), self._options.get("charging_entity")),
        )

    async def _update_reports(self) -> None:
        """Replace all periods together using a common local cutoff."""
        from homeassistant.util import dt as dt_util

        now = dt_util.as_local(datetime.now(UTC))
        try:
            self.reports = {period: await self.async_statistics(period, now) for period in Period}
        except (sqlite3.Error, OSError, ValueError, RuntimeError):
            # A failed aggregate must not invalidate an otherwise successful import.
            import logging

            logging.getLogger(__name__).warning("Local charging statistics unavailable")
            self.reports = {}

    async def async_start_reports(self, hass: HomeAssistant) -> None:
        from homeassistant.helpers.event import async_track_time_change

        async def midnight(_now: datetime) -> None:
            async with self._lock:
                if self._closed:
                    return
                await self._update_reports()
                for listener in tuple(self._listeners):
                    listener()

        if not self._closed and self._cancel_midnight is None:
            await self._update_reports()
            self._cancel_midnight = async_track_time_change(
                hass, midnight, hour=0, minute=0, second=0
            )

    async def _read(self) -> History:
        return await self._store.async_history(
            self._charger, self._options["minimum_kwh"],
            minimum_minutes=self._options["minimum_minutes"],
            minimum_kw=self._options["minimum_kw"],
            soc=self._options.get("soc_entity"), odo=self._options.get("odometer_entity"),
        )

    async def async_refresh_vehicle(self) -> None:
        """Refresh local matches without changing cloud sync status or cooldown."""
        async with self._lock:
            if self._closed:
                return
            history = await self._read()
            previous = self.reports
            if self._cancel_midnight:
                await self._update_reports()
            changed = previous.keys() != self.reports.keys() or any(
                replace(old, as_of=self.reports[key].as_of) != self.reports[key]
                for key, old in previous.items()
            )
            if not self._closed and (history != self.history or changed):
                self.history = history
                for listener in tuple(self._listeners):
                    listener()

    async def async_load(self) -> None:
        self.history = await self._read()
        saved = await self._state.async_load()
        if saved is not None and not isinstance(saved, dict):
            raise ValueError("Invalid sync state")
        if saved:
            self.status = {key: saved[key] for key in _STATUS_KEYS if key in saved}
            self.status.setdefault("status", "interrupted")
            # Never silently discard a corrupted cooldown and start new requests.
            for key in ("last_attempt", "last_success", "next_allowed", "history_target", "history_cursor"):
                if key in self.status:
                    stamp = datetime.fromisoformat(self.status[key])
                    if stamp.utcoffset() is None:
                        raise ValueError("Invalid sync timestamp")
            failures = self.status.get("transient_failures", 0)
            if type(failures) is not int or not 0 <= failures <= 5:
                raise ValueError("Invalid retry state")
        if self.status["status"] == "syncing":
            self.status["status"] = "interrupted"
        if success := self.status.get("last_success"):
            self.last_success = datetime.fromisoformat(success)

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    async def async_close(self) -> None:
        self._closed = True
        if self._cancel:
            self._cancel()
            self._cancel = None
        if self._cancel_midnight:
            self._cancel_midnight()
            self._cancel_midnight = None
        self._listeners.clear()
        async with self._lock:
            pass

    def start_schedule(self, hass: HomeAssistant) -> None:
        """Arm a single timer after cached entities have been set up."""
        if not self._times or self._closed or self._cancel:
            return
        self._arm(hass, datetime.now(UTC), startup=True)

    def _arm(self, hass: HomeAssistant, now: datetime, *, startup: bool = False) -> None:
        from homeassistant.helpers.event import async_track_point_in_utc_time
        from homeassistant.util import dt as dt_util

        if self._closed:
            return
        previous, target = surrounding_slots(dt_util.as_local(now), self._times)
        attempted = self.status.get("last_attempt")
        if startup and (
            not attempted or (
                self.status.get("schedule", self._times) == self._times
                and datetime.fromisoformat(attempted) < previous
            )
        ):
            # Give setup time to finish. A nearby regular slot covers the same window.
            target = min(target, now + timedelta(seconds=5))
        if until := self.status.get("next_allowed"):
            target = max(target, datetime.fromisoformat(until))

        async def run(fired: datetime) -> None:
            if self._closed or self._cancel is not cancel:
                return
            self._cancel = None
            try:
                await self.async_sync()
            except SyncError as err:
                if str(err) == "invalid_auth" and not self._closed:
                    self.entry.async_start_reauth(hass)
            finally:
                self._arm(hass, max(target, fired, datetime.now(UTC)))

        cancel = async_track_point_in_utc_time(hass, run, target)
        self._cancel = cancel

    async def _publish(self, history: History | None = None) -> None:
        from homeassistant.exceptions import HomeAssistantError

        try:
            await self._state.async_save(dict(self.status))
        except (OSError, HomeAssistantError):
            self.status["status"] = "storage_error"
            if self.last_success is None:
                self.status.pop("last_success", None)
            else:
                self.status["last_success"] = self.last_success.isoformat()
            raise SyncError("storage_error") from None
        else:
            if history is not None:
                self.history = history
                self.last_success = datetime.fromisoformat(self.status["last_success"])
                if self._cancel_midnight:
                    await self._update_reports()
        finally:
            for listener in tuple(self._listeners):
                listener()

    def remaining_wait(self) -> str:
        """Format the actual lockout, including any server-directed delay."""
        until = datetime.fromisoformat(self.status["next_allowed"])
        seconds = max(1, ceil((until - datetime.now(UTC)).total_seconds()))
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours}h {minutes}m {seconds}s" if hours else f"{minutes}m {seconds}s"

    async def _backfill(
        self, start: datetime, now: datetime
    ) -> tuple[list[ChargeEvent], datetime | None]:
        """Advance at most one older interval, keeping a fixed target across restarts."""
        requested = min(30, self._options["initial_days"])
        if "history_target" not in self.status:
            self.status.update(
                requested_days=requested,
                history_target=(now - timedelta(days=requested)).isoformat(),
                history_cursor=start.isoformat(),
            )
        target = datetime.fromisoformat(self.status["history_target"])
        cursor = datetime.fromisoformat(self.status["history_cursor"])
        self.status["backfill_pending"] = cursor > target
        if not self.last_success or cursor <= target or self.status.get("backfill_paused"):
            return [], None
        older = max(target, cursor - timedelta(days=3))
        try:
            events = await self._client.fetch_sessions(self._charger, older, cursor)
        except (RateLimited, AuthenticationError, ConnectionFailure):
            raise
        except EmporiaError:
            # A rejected historical range must not block every future routine sync.
            self.status["backfill_paused"] = True
            raise
        return events, older

    async def async_sync(self) -> None:
        # A vehicle refresh may briefly own the snapshot lock. Only another
        # cloud request should cause a scheduled or manual sync to be refused.
        if self._closed or self._sync_lock.locked():
            raise SyncError("busy")
        async with self._sync_lock, self._lock:
            if self._closed:
                raise SyncError("busy")
            now = datetime.now(UTC)
            if until := self.status.get("next_allowed"):
                if now < datetime.fromisoformat(until):
                    raise SyncError("cooldown")
            option = "lookback_days" if self.last_success else "initial_days"
            days = min(self._options[option], 3)
            start = now - timedelta(days=days)
            try:
                next_allowed = now + timedelta(minutes=self._options["cooldown_minutes"])
            except OverflowError:
                raise SyncError("invalid_cooldown") from None
            self.status.update(
                status="syncing", last_attempt=now.isoformat(),
                schedule=self._times,
                next_allowed=next_allowed.isoformat(), window_days=days,
                window_limited=days < self._options[option],
            )
            if self.last_success and self.last_success < start:
                self.status["history_gap"] = True
            if not self.last_success and self.status["window_limited"]:
                self.status["initial_import_limited"] = True
            await self._publish()
            try:
                events = await self._client.fetch_sessions(self._charger, start, now)
                older_events, cursor = await self._backfill(start, now)
                # Keep both windows in a single transaction, preferring the current response.
                combined = {e.event_id: e for e in older_events + events}
                await self._store.async_upsert(list(combined.values()))
                history = await self._read()
            except RateLimited as err:
                error = "rate_limited"
                try:
                    retry = datetime.now(UTC) + timedelta(seconds=err.retry_after)
                except OverflowError:
                    retry = datetime.max.replace(tzinfo=UTC)
                self.status["next_allowed"] = max(next_allowed, retry).isoformat()
            except AuthenticationError:
                error = "invalid_auth"
            except ConnectionFailure:
                error = "cannot_connect"
            except EmporiaError:
                error = "invalid_response"
            except (sqlite3.Error, OSError, ValueError, RuntimeError):
                error = "storage_error"
            else:
                if cursor is not None:
                    self.status.update(
                        history_cursor=cursor.isoformat(),
                        backfill_pending=cursor > datetime.fromisoformat(self.status["history_target"]),
                    )
                self.status.update(
                    status="success", last_success=datetime.now(UTC).isoformat(),
                    transient_failures=0,
                )
                await self._publish(history)
                return
            if error in ("cannot_connect", "rate_limited", "invalid_response"):
                failures = min(5, self.status.get("transient_failures", 0) + 1)
                self.status["transient_failures"] = failures
                delay = timedelta(minutes=15 * 2 ** (failures - 1))
                self.status["next_allowed"] = max(
                    datetime.fromisoformat(self.status["next_allowed"]), datetime.now(UTC) + delay
                ).isoformat()
            self.status["status"] = error
            await self._publish()
            raise SyncError(error)
