import logging
from homeassistant.components.number import NumberEntity
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.exceptions import HomeAssistantError
from .const import DOMAIN, REG_URAT, REG_IRAT, REG_ADDR, REG_SWITCH_OUT

_LOGGER = logging.getLogger(__name__)

# key, 名称, 寄存器, 最小, 最大, 步长, 默认值
CONTROL_NUMBERS = [
    ("voltage_ratio", "⚠️ 电压变比 (慎改)", REG_URAT, 1.0, 999.9, 0.1, 1.0),
    ("current_ratio", "⚠️ 电流变比 (慎改)", REG_IRAT, 1, 9999, 1, 1),
    ("comm_address", "⚠️ 通信地址 (改后需改网关)", REG_ADDR, 1, 247, 1, 1),
    ("switch_out", "⚠️ 开关量输出 (000DH)", REG_SWITCH_OUT, 0, 255, 1, 0),
]

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        ChintNumber(coordinator, entry, key, name, reg, lo, hi, step, default)
        for key, name, reg, lo, hi, step, default in CONTROL_NUMBERS
    ])

class ChintNumber(CoordinatorEntity, NumberEntity):
    def __init__(self, coordinator, entry, key, name, reg_addr, min_v, max_v, step, default):
        super().__init__(coordinator)
        self.reg_addr = reg_addr
        self.key = key
        self._default = default
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_native_min_value = min_v
        self._attr_native_max_value = max_v
        self._attr_native_step = step
        # 高危写控制：归入配置分类并默认禁用，需要时在实体设置里手动启用。
        self._attr_entity_category = EntityCategory.CONFIG
        self._attr_entity_registry_enabled_default = False
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def native_value(self):
        return self.coordinator.data.get(self.key, self._default)

    async def async_set_native_value(self, value: float) -> None:
        # 电压/电流变比乘积不得超过 1000000（说明书备注 4）
        if self.key in ("voltage_ratio", "current_ratio"):
            v_ratio = self.coordinator.data.get("voltage_ratio", 1.0)
            i_ratio = self.coordinator.data.get("current_ratio", 1)
            if self.key == "voltage_ratio":
                new_v, new_i = value, i_ratio
            else:
                new_v, new_i = v_ratio, int(value)
            if (new_v * new_i) > 1000000:
                raise HomeAssistantError(
                    f"修改失败：电压变比({new_v}) × 电流变比({new_i}) 超过 1,000,000 上限。"
                )

        # 电压变比带 1 位小数：说明书 1~999.9，寄存器存 value×10
        write_val = int(round(value * 10)) if self.key == "voltage_ratio" else int(value)

        _LOGGER.warning("⚠️ 正在修改电表底层参数 [%s] 为 %s，请确认输入无误！", self._attr_name, value)

        try:
            await self.coordinator.async_write_register(self.reg_addr, write_val)
            if self.coordinator.data is not None:
                self.coordinator.data[self.key] = value
            self.async_write_ha_state()
        except Exception as err:
            _LOGGER.error("写入 %s 失败: %s", self.key, err)
            raise HomeAssistantError(f"写入电表失败: {err}")
