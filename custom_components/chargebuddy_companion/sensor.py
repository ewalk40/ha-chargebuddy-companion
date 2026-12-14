"""Charge history sensors backed entirely by the local snapshot."""

from dataclasses import asdict
from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfEnergy, UnitOfLength, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ChargeCoordinator
from .entity import ChargeEntity
from .matching import ChargeMatch, Sample
from .statistics import Period

SENSORS = (
    SensorEntityDescription(key="last_charge"),
    SensorEntityDescription(key="charge_time"),
    SensorEntityDescription(
        key="last_charge_energy", device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
    ),
    SensorEntityDescription(key="last_charge_start", device_class=SensorDeviceClass.TIMESTAMP),
    SensorEntityDescription(key="last_charge_end", device_class=SensorDeviceClass.TIMESTAMP),
    SensorEntityDescription(
        key="last_charge_duration", device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        entity_registry_enabled_default=False,
    ),
    SensorEntityDescription(key="charging_history"),
    SensorEntityDescription(
        key="last_sync", device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


SOC_SENSORS = (
    SensorEntityDescription(
        key="last_charge_start_soc", device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE, suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="last_charge_end_soc", device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE, suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="last_charge_soc_gained", native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
    ),
)

DISTANCE_SENSORS = tuple(
    SensorEntityDescription(
        key=key, device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS, suggested_display_precision=2,
    )
    for key in ("last_charge_odometer", "distance_between_charges", "distance_since_last_charge")
)


def _vehicle_attributes(match: ChargeMatch) -> dict:
    """Keep historical distances in their original unit and omit live mileage."""
    data = {}
    for name, sample in (("start_soc", match.start_soc), ("end_soc", match.end_soc),
                         ("odometer", match.odometer)):
        if sample is not None:
            data[name] = sample.value
            data[f"{name}_quality"] = sample.quality
    if match.gain is not None:
        data["soc_gained_pp"] = match.gain
    if match.odometer is not None:
        data["distance_unit"] = match.odometer.unit
        if match.distance_between is not None:
            data["distance_between"] = match.distance_between
    return data


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    entities = [ChargeSensor(entry.runtime_data, desc) for desc in SENSORS]
    if entry.options.get("soc_entity"):
        entities.extend(VehicleSensor(entry.runtime_data, desc) for desc in SOC_SENSORS)
    if entry.options.get("odometer_entity"):
        entities.extend(VehicleSensor(entry.runtime_data, desc) for desc in DISTANCE_SENSORS)
    entities.extend(StatisticsSensor(entry.runtime_data, period) for period in Period)
    async_add_entities(entities)


class ChargeSensor(ChargeEntity, SensorEntity):
    # The complete event log already lives in SQLite. Avoid duplicating it in Recorder.
    _unrecorded_attributes = frozenset({"events"})

    def __init__(self, coordinator: ChargeCoordinator, description: SensorEntityDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.subscribe(self.async_write_ha_state))

    @property
    def native_value(self) -> datetime | float | int | str | None:
        key = self.entity_description.key
        history = self.coordinator.history
        if key == "last_sync":
            return self.coordinator.last_success
        if key == "charging_history":
            return history.count if history.count or self.coordinator.last_success else None
        if (latest := history.latest) is None:
            return None
        if key in ("charge_time", "last_charge"):
            hours, remainder = divmod(round(latest.duration_seconds), 3600)
            minutes, seconds = divmod(remainder, 60)
            duration = f"{hours}h {minutes}m {seconds}s"
            if key == "last_charge":
                return f"{latest.energy_kwh:.2f} kWh in {duration}"
            return duration
        return {
            "last_charge_energy": latest.energy_kwh,
            "last_charge_start": latest.start,
            "last_charge_end": latest.end,
            "last_charge_duration": latest.duration_seconds,
        }[key]

    @property
    def extra_state_attributes(self) -> dict | None:
        if self.entity_description.key == "last_sync":
            return dict(self.coordinator.status)
        if self.entity_description.key == "charging_history":
            history = self.coordinator.history
            costs = dict(history.costs)
            vehicle = {m.event_id: _vehicle_attributes(m) for m in history.matches}
            return {"events": [
                {
                    "event_id": event.event_id,
                    "start": event.start.isoformat(),
                    "end": event.end.isoformat(),
                    "energy_kwh": event.energy_kwh,
                    "duration_seconds": event.duration_seconds,
                    **({"cost": {"amount": cost.amount, "currency": cost.currency}}
                       if (cost := costs.get(event.event_id)) else {}),
                    **({"vehicle": vehicle[event.event_id]} if vehicle.get(event.event_id) else {}),
                }
                for event in history.recent
            ]}
        return None


class VehicleSensor(ChargeSensor):
    """Use only the latest qualifying event, even when its match is incomplete."""

    @property
    def _match(self) -> ChargeMatch | None:
        matches = self.coordinator.history.matches
        return matches[0] if matches else None

    def _sample(self, match: ChargeMatch) -> Sample | None:
        return {
            "last_charge_start_soc": match.start_soc,
            "last_charge_end_soc": match.end_soc,
            "last_charge_odometer": match.odometer,
        }.get(self.entity_description.key)

    @property
    def native_value(self) -> float | None:
        match = self._match
        if match is None:
            return None
        key = self.entity_description.key
        if key == "last_charge_soc_gained":
            return match.gain
        if key in ("last_charge_start_soc", "last_charge_end_soc"):
            sample = self._sample(match)
            return sample.value if sample else None
        if match.odometer is None:
            return None
        value = {
            "last_charge_odometer": match.odometer.value,
            "distance_between_charges": match.distance_between,
            "distance_since_last_charge": match.distance_since,
        }[key]
        if value is None:
            return None
        # Keep a stable native unit even when the source changes from mi to km.
        return value * 1.609344 if match.odometer.unit == "mi" else value

    @property
    def extra_state_attributes(self) -> dict | None:
        if (match := self._match) and (sample := self._sample(match)):
            return {"match_quality": sample.quality, "observed_at": sample.observed_at.isoformat()}
        return None


class StatisticsSensor(ChargeSensor):
    """One local energy total per period, with bounded card data."""

    def __init__(self, coordinator: ChargeCoordinator, period: Period) -> None:
        self.period = period
        super().__init__(coordinator, SensorEntityDescription(
            key=f"statistics_{period.value}",
            device_class=SensorDeviceClass.ENERGY,
            native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            suggested_display_precision=2,
        ))

    @property
    def native_value(self) -> float | None:
        report = self.coordinator.reports.get(self.period)
        return report.energy_kwh if report and report.count else None

    @property
    def extra_state_attributes(self) -> dict | None:
        report = self.coordinator.reports.get(self.period)
        if not report or (not report.count and not self.coordinator.last_success):
            return None
        efficiency = report.efficiency
        return {
            "period": self.period.value,
            "period_start": report.start.isoformat() if report.start else None,
            "count": report.count,
            "energy_kwh": report.energy_kwh,
            "duration_seconds": report.duration_seconds,
            "average_energy_kwh": report.average_energy_kwh,
            "average_duration_seconds": report.average_duration_seconds,
            "average_power_kw": report.average_power_kw,
            "first_charge": report.first_charge.isoformat() if report.first_charge else None,
            "last_charge": report.last_charge.isoformat() if report.last_charge else None,
            "vehicle_name": report.vehicle_name,
            "unpriced_count": report.unpriced_count,
            "costs": [
                {**asdict(cost), "per_session": cost.per_session, "per_kwh": cost.per_kwh}
                for cost in report.costs
            ],
            "efficiency": None if efficiency is None else {
                **asdict(efficiency),
                "distance_per_kwh": efficiency.distance_per_kwh,
                "battery_distance_per_kwh": efficiency.battery_distance_per_kwh,
            },
        }
