"""Charge history sensors backed entirely by the local snapshot."""

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ChargeCoordinator
from .entity import ChargeEntity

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


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(ChargeSensor(entry.runtime_data, desc) for desc in SENSORS)


class ChargeSensor(ChargeEntity, SensorEntity):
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
            return {"events": [
                {
                    "event_id": event.event_id,
                    "start": event.start.isoformat(),
                    "end": event.end.isoformat(),
                    "energy_kwh": event.energy_kwh,
                    "duration_seconds": event.duration_seconds,
                }
                for event in self.coordinator.history.recent
            ]}
        return None
