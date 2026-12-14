"""Calendar periods and charger-side metrics for locally recorded events."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from enum import StrEnum
from math import fsum

from .efficiency import Efficiency
from .pricing import Costs, RateBook


class Period(StrEnum):
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"
    LAST_30_DAYS = "last_30_days"
    LIFETIME = "lifetime"


def period_start(period: Period, local_now: datetime, week_start: int = 0) -> datetime | None:
    """Return UTC midnight boundary in the supplied local zone. Monday is 0."""
    if local_now.utcoffset() is None:
        raise ValueError("Local time must include a timezone")
    if week_start not in range(7):
        raise ValueError("Week start must be 0 through 6")
    today = local_now.date()
    match period:
        case Period.WEEK:
            first = today - timedelta(days=(today.weekday() - week_start) % 7)
        case Period.MONTH:
            first = today.replace(day=1)
        case Period.YEAR:
            first = today.replace(month=1, day=1)
        case Period.LAST_30_DAYS:
            first = today - timedelta(days=29)
        case Period.LIFETIME:
            return None
        case _:
            raise ValueError("Unknown reporting period")
    return datetime.combine(first, time.min, local_now.tzinfo).astimezone(UTC)


@dataclass(frozen=True)
class Statistics:
    """Totals only cover stored events. No claim of complete cloud coverage."""

    start: datetime | None
    as_of: datetime
    count: int
    energy_kwh: float
    duration_seconds: float
    first_charge: datetime | None
    last_charge: datetime | None
    costs: tuple[Costs, ...] = ()
    efficiency: Efficiency | None = None
    vehicle_name: str | None = None

    @property
    def unpriced_count(self) -> int:
        return self.count - sum(c.count for c in self.costs)

    @property
    def average_energy_kwh(self) -> float | None:
        return self.energy_kwh / self.count if self.count else None

    @property
    def average_duration_seconds(self) -> float | None:
        return self.duration_seconds / self.count if self.count else None

    @property
    def average_power_kw(self) -> float | None:
        return self.energy_kwh * 3600 / self.duration_seconds if self.duration_seconds else None


def summarize(
    rows: Iterable[tuple[str, str, float]], start: datetime | None, as_of: datetime,
    rates: RateBook | None = None,
) -> Statistics:
    """Aggregate UTC rows ordered by start. Weight power by active duration."""
    groups: dict[str, list[Costs]] = {}
    energy = []
    duration = timedelta()
    first = last = None
    for begin, end, kwh in rows:
        last = datetime.fromisoformat(begin)
        if first is None:
            first = last
        finish = datetime.fromisoformat(end)
        duration += finish - last
        if rates and (cost := rates.estimate(last, finish, kwh)):
            groups.setdefault(cost.currency, []).append(cost)
        energy.append(kwh)
    costs = tuple(
        Costs(code, len(items), fsum(c.energy_kwh for c in items), fsum(c.amount for c in items))
        for code, items in sorted(groups.items())
    )
    return Statistics(start, as_of, len(energy), fsum(energy), duration.total_seconds(),
                      first, last, costs)
