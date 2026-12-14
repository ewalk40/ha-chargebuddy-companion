"""Vehicle estimates over paired qualifying sessions, newest first."""

from dataclasses import dataclass
from math import fsum

from .matching import ChargeMatch
from .sessions import ChargeEvent


@dataclass(frozen=True)
class Profile:
    name: str | None = None
    capacity_kwh: float | None = None
    soc: str | None = None
    odo: str | None = None
    detect_away: bool = False
    charging_entity: str | None = None


@dataclass(frozen=True)
class Efficiency:
    unit: str | None
    intervals: int
    distance: float
    charger_kwh: float
    battery_intervals: int
    battery_distance: float
    battery_kwh: float
    charge_cycles: float | None
    suspected_away_intervals: int | None

    @property
    def distance_per_kwh(self) -> float | None:
        return self.distance / self.charger_kwh if self.charger_kwh else None

    @property
    def battery_distance_per_kwh(self) -> float | None:
        return self.battery_distance / self.battery_kwh if self.battery_kwh else None


def efficiency(
    events: tuple[ChargeEvent, ...], matches: tuple[ChargeMatch, ...],
    count: int, profile: Profile, flagged: frozenset[str] = frozenset(),
) -> Efficiency:
    """The optional extra predecessor supplies a baseline only."""
    unit = next((m.odometer.unit for m in matches[:count] if m.odometer), None)
    distances = []
    energy = []
    battery_distances = []
    used = []
    gains = []
    for i, match in enumerate(matches[:count]):
        if match.gain is not None:
            gains.append(match.gain)
        if match.event_id in flagged:
            continue
        distance = match.distance_between
        if (not match.odometer or not distance or events[i].energy_kwh <= 0
                or i + 1 >= len(matches)):
            continue
        if match.odometer.unit != unit:
            distance *= 1.609344 if unit == "km" else 1 / 1.609344
        previous = matches[i + 1].end_soc
        # Reject obvious net charging between sessions for both estimates.
        drop = None
        if previous and match.start_soc:
            drop = previous.value - match.start_soc.value
            if drop <= 0 or previous.observed_at >= match.start_soc.observed_at:
                continue
        distances.append(distance)
        energy.append(events[i].energy_kwh)
        if profile.capacity_kwh and drop is not None:
            battery_distances.append(distance)
            used.append(profile.capacity_kwh * drop / 100)
    return Efficiency(
        unit, len(distances), fsum(distances), fsum(energy),
        len(used), fsum(battery_distances), fsum(used),
        fsum(gains) / 100 if gains else None,
        len(flagged) if profile.detect_away else None,
    )
