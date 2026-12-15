import logging
from homeassistant.components.number import NumberEntity
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.exceptions import HomeAssistantError
from .const import DOMAIN, REG_URAT, REG_IRAT

_LOGGER = logging.getLogger(__name__)

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        ChintNumber(coordinator, entry, "voltage_ratio", "⚠️ 电压变比 (慎改)", REG_URAT, 1.0, 999.9, 0.1),
        ChintNumber(coordinator, entry, "current_ratio", "⚠️ 电流变比 (慎改)", REG_IRAT, 1, 9999, 1)
    ])

class ChintNumber(CoordinatorEntity, NumberEntity):
    def __init__(self, coordinator, entry, key, name, reg_addr, min_v, max_v, step):
        super().__init__(coordinator)
        self.reg_addr = reg_addr
        self.key = key
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_native_min_value = min_v
        self._attr_native_max_value = max_v
        self._attr_native_step = step
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def native_value(self):
        return self.coordinator.data.get(self.key, 1.0 if self.key == "voltage_ratio" else 1)

    async def async_set_native_value(self, value: float) -> None:
        v_ratio = self.coordinator.data.get("voltage_ratio", 1.0)
        i_ratio = self.coordinator.data.get("current_ratio", 1)
        
        if self.key == "voltage_ratio":
            new_v, new_i = value, i_ratio
        else:
            new_v, new_i = v_ratio, int(value)

        if (new_v * new_i) > 1000000:
            raise HomeAssistantError(f"修改失败：电压变比({new_v}) × 电流变比({new_i}) 超过了 1,000,000 的上限。")

        write_val = int(round(value * 10)) if self.key == "voltage_ratio" else int(value)

        _LOGGER.warning(f"⚠️ 正在修改电表底层参数 [{self._attr_name}] 为 {value}，请确认输入无误！")

        try:
            await self.coordinator.async_write_register(self.reg_addr, write_val)
            await self.coordinator.async_request_refresh()
        except Exception as err:
            _LOGGER.error(f"写入变比失败: {err}")
            raise HomeAssistantError(f"写入电表失败: {err}")
