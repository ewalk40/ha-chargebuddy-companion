"""Calendar and SQLite reporting tests for multiple chargers."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from custom_components.chargebuddy_companion.sessions import ChargeEvent
from custom_components.chargebuddy_companion.statistics import Period, period_start
from custom_components.chargebuddy_companion.storage import HistoryStore
from custom_components.chargebuddy_companion.pricing import Rate, RateBook, price
from test_schedule import eastern_2026


class StatisticsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        hass = SimpleNamespace(config=SimpleNamespace(path=root.joinpath),
                               async_add_executor_job=asyncio.to_thread)
        self.store = HistoryStore(hass, "example")
        self.now = datetime(2026, 3, 9, 12, tzinfo=eastern_2026())
        start = datetime(2026, 3, 9, 4, tzinfo=UTC)
        self.event = ChargeEvent("one", "a", "parent", None, None, start,
                                 start + timedelta(hours=1), 10, None, None)

    async def test_fixed_changes(self):
        await self.store.async_upsert([self.event])
        at = self.event.start
        await self.store.async_rates(Rate(at + timedelta(days=1), "fixed", "USD", .2), [])
        for period in Period:
            result = await self.report(period)
            self.assertEqual(result.costs[0].amount, 2)
            self.assertEqual(result.unpriced_count, 0)
        await self.store.async_rates(Rate(at + timedelta(days=2), "fixed", "EUR", .5), [])
        self.assertEqual((await self.report()).costs[0].currency, "USD")

    async def test_dynamic(self):
        at = self.event.start
        first = Rate(at, "sensor.price", "EUR", -.1)
        later = replace(first, at=at + timedelta(minutes=15), value=.3)
        await self.store.async_rates(later, [first])
        await self.store.async_upsert([self.event])
        cost, = (await self.report()).costs
        self.assertAlmostEqual(cost.per_session, 2)
        self.assertAlmostEqual(cost.per_kwh, .2)
        await self.store.async_rates(replace(later, at=at + timedelta(minutes=40), value=None), [])
        self.assertEqual((await self.report()).unpriced_count, 1)

    async def test_currency_groups_and_disabled_gap(self):
        at = self.event.start
        hour = timedelta(hours=1)
        for i, (mode, code, value) in enumerate([
            ("fixed", "USD", .2), ("off", "", None), ("fixed", "CAD", .3)
        ]):
            await self.store.async_rates(Rate(at + i * hour, mode, code, value), [])
            await self.store.async_upsert([replace(
                self.event, event_id=str(i), start=at + i * hour, end=at + (i + 1) * hour
            )])
        report = await self.report()
        self.assertEqual(report.unpriced_count, 1)
        self.assertEqual([(c.currency, c.amount) for c in report.costs], [("CAD", 3), ("USD", 2)])

    def test_boundaries(self):
        at, end = self.event.start, self.event.end
        rate = Rate(at, "fixed", "USD", 0)
        switch = Rate(end, "fixed", "CAD", .3)
        book = RateBook([rate, switch])
        self.assertEqual(book.estimate(at, end, 10).amount, 0)
        self.assertIsNone(book.estimate(at, end + timedelta(seconds=1), 10))
        self.assertIsNone(book.estimate(at - timedelta(seconds=1), end, 10))

    def test_sensor_units(self):
        state = SimpleNamespace(attributes={"unit_of_measurement": "USD/kWh"}, state="0.15")
        self.assertEqual(price(state, "USD"), .15)
        self.assertIsNone(price(state, "CAD"))
        for state.state in ["unavailable", "nan", "inf"]:
            self.assertIsNone(price(state, "USD"))

    def test_local_boundaries(self):
        for period, expected in [
            (Period.WEEK, (3, 9, 4)), (Period.MONTH, (3, 1, 5)),
            (Period.YEAR, (1, 1, 5)), (Period.LAST_30_DAYS, (2, 8, 5)),
        ]:
            self.assertEqual(period_start(period, self.now), datetime(2026, *expected, tzinfo=UTC))
        self.assertIsNone(period_start(Period.LIFETIME, self.now))
        self.assertEqual(period_start(Period.WEEK, self.now, 6), datetime(2026, 3, 8, 5, tzinfo=UTC))
        fall = datetime(2026, 11, 1, 12, tzinfo=eastern_2026())
        self.assertEqual(period_start(Period.MONTH, fall), datetime(2026, 11, 1, 4, tzinfo=UTC))

    async def report(self, period=Period.WEEK, **kwargs):
        return await self.store.async_statistics("one", period, self.now, **kwargs)

    async def test_combined_session_filters(self):
        e = self.event
        pulse = replace(e, event_id="pulse", energy_kwh=.0001, end=e.start + timedelta(seconds=6))
        warmup = replace(e, event_id="warm", energy_kwh=.6, start=e.end,
                         end=e.end + timedelta(minutes=30))
        await self.store.async_upsert([pulse, warmup, e])
        for minutes, power, count in [(0, 0, 3), (1, 0, 2), (30, 1.2, 2), (30, 1.21, 1),
                                      (60, 10, 1), (60.01, 0, 0), (0, 10.01, 0)]:
            filters = dict(minimum_kwh=0, minimum_minutes=minutes, minimum_kw=power)
            history = await self.store.async_history("one", **filters)
            self.assertEqual(history.count, count)
            self.assertEqual(len(history.recent), count)
            if count == 1:
                self.assertEqual(history.latest.event_id, e.event_id)
            for period in Period:
                self.assertEqual((await self.report(period, **filters)).count, count)
        self.assertEqual((await self.store.async_history("one", 0)).count, 3)

    async def test_filter_before_limit(self):
        e = self.event
        await self.store.async_upsert([e] + [
            replace(e, event_id=str(i), start=e.end, end=e.end + timedelta(seconds=59, microseconds=999999))
            for i in range(55)
        ])
        history = await self.store.async_history("one", minimum_minutes=1)
        self.assertEqual(history.count, 1)
        self.assertEqual(history.latest.event_id, e.event_id)

    async def test_invalid_thresholds(self):
        for bad in ({"minimum_kw": -1}, {"minimum_minutes": float("inf")}):
            with self.assertRaises(ValueError):
                await self.store.async_history("one", **bad)
            with self.assertRaises(ValueError):
                await self.report(**bad)

    async def test_empty_and_invalid(self):
        result = await self.report()
        self.assertEqual(result.count, 0)
        self.assertIsNone(result.average_duration_seconds)
        self.assertIsNone(result.average_energy_kwh)
        self.assertIsNone(result.average_power_kw)
        self.assertIsNone(result.first_charge)
        with self.assertRaises(ValueError):
            await self.report(minimum_kwh=float("nan"))
        with self.assertRaises(ValueError):
            await self.report(week_start=7)
        with self.assertRaises(ValueError):
            period_start(Period.MONTH, self.now.replace(tzinfo=None))

    async def test_overnight_filters_and_completion(self):
        e = self.event
        overnight = replace(e, event_id="b", start=e.start - timedelta(hours=2), energy_kwh=12)
        await self.store.async_upsert([
            e, overnight, replace(e, charger_id="two"),
            replace(e, event_id="small", energy_kwh=0.5),
            replace(e, event_id="later", end=self.now + timedelta(seconds=1)),
        ])
        self.assertEqual((await self.report()).count, 1)
        self.assertEqual((await self.report(minimum_kwh=0)).energy_kwh, 10.5)
        report = await self.report(week_start=6)
        self.assertEqual(report.count, 2)
        self.assertEqual(report.average_power_kw, 5.5)
        self.assertEqual(report.average_energy_kwh, 11)
        self.assertEqual(report.average_duration_seconds, 7200)
        self.assertEqual(report.first_charge, overnight.start)
        self.assertEqual(report.last_charge, e.start)

    async def test_full_history_precision_and_corrections(self):
        events = [replace(self.event, event_id=str(i), energy_kwh=1.125,
                          end=self.event.end + timedelta(milliseconds=125)) for i in range(64)]
        await self.store.async_upsert(events)
        await self.store.async_upsert([replace(events[0], energy_kwh=2.125)])
        self.assertEqual(len((await self.store.async_history("one")).recent), 50)
        result = await self.report(Period.LIFETIME)
        self.assertEqual(result.count, 64)
        self.assertEqual(result.energy_kwh, 73)
        self.assertEqual(result.duration_seconds, 64 * 3600.125)
