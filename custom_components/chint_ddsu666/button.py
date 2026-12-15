import logging
from homeassistant.components.button import ButtonEntity
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import DOMAIN, REG_CLEAR_E

_LOGGER = logging.getLogger(__name__)

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ChintResetButton(coordinator, entry)])

class ChintResetButton(CoordinatorEntity, ButtonEntity):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self._attr_name = "⚠️ 电能清零 (不可逆)"
        self._attr_unique_id = f"{entry.entry_id}_reset_energy"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_press(self) -> None:
        _LOGGER.warning("⚠️ 用户触发了电表清零操作！所有历史累积电能将被清空。")
        await self.coordinator.async_write_register(REG_CLEAR_E, 1)
        await self.coordinator.async_request_refresh()
