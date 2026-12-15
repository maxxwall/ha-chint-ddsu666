import logging
from homeassistant.components.select import SelectEntity
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import DOMAIN, REG_BAUD

_LOGGER = logging.getLogger(__name__)
BAUD_OPTIONS = {"1200": 0, "2400": 1, "4800": 2, "9600": 3}
# 反向映射：寄存器原始值 -> 界面显示值
BAUD_BY_CODE = {code: label for label, code in BAUD_OPTIONS.items()}

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ChintBaudSelect(coordinator, entry)])

class ChintBaudSelect(CoordinatorEntity, SelectEntity):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self._attr_name = "⚠️ 波特率 (需同步网关)"
        self._attr_unique_id = f"{entry.entry_id}_baudrate"
        self._attr_options = list(BAUD_OPTIONS.keys())
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def current_option(self) -> str | None:
        data = self.coordinator.data or {}
        code = data.get("baud_rate_code")
        if code is None:
            return None
        return BAUD_BY_CODE.get(code)

    async def async_select_option(self, option: str) -> None:
        val = BAUD_OPTIONS.get(option)
        if val is not None:
            _LOGGER.warning(f"⚠️ 正在将电表波特率修改为 {option}。请务必立即修改网关的串口波特率，否则电表将彻底断连！")
            await self.coordinator.async_write_register(REG_BAUD, val)
            # 写入后本地乐观更新，避免界面一直显示旧值/unknown
            if self.coordinator.data is not None:
                self.coordinator.data["baud_rate_code"] = val
            self.async_write_ha_state()
