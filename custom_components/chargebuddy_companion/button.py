"""On-demand charging history sync."""

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import SyncError
from .entity import ChargeEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([SyncButton(entry.runtime_data, "sync")])


class SyncButton(ChargeEntity, ButtonEntity):
    async def async_press(self) -> None:
        try:
            await self.coordinator.async_sync()
        except SyncError as err:
            if str(err) == "invalid_auth":
                self.coordinator.entry.async_start_reauth(self.hass)
            if str(err) == "cooldown":
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="cooldown",
                    translation_placeholders={"remaining": self.coordinator.remaining_wait()},
                ) from None
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key=str(err)
            ) from None
