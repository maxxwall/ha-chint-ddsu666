import logging
from homeassistant.components.select import SelectEntity
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import DOMAIN, REG_BAUD, REG_PROTOCOL

_LOGGER = logging.getLogger(__name__)

BAUD_OPTIONS = {"1200": 0, "2400": 1, "4800": 2, "9600": 3}
BAUD_BY_CODE = {code: label for label, code in BAUD_OPTIONS.items()}

# 说明书：ChangeProtocol 数据为 2 = Modbus-RTU，1 = DL/T645-2007。
# 注意：切到 645 后 Modbus 读将失效（本集成依赖 Modbus），属高危操作。
PROTOCOL_OPTIONS = {"Modbus-RTU": 2, "DL/T645-2007": 1}
PROTOCOL_BY_CODE = {code: label for label, code in PROTOCOL_OPTIONS.items()}

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        ChintSelect(
            coordinator, entry,
            key="baud_rate_code", name="⚠️ 波特率 (需同步网关)",
            reg=REG_BAUD, options=BAUD_OPTIONS, by_code=BAUD_BY_CODE,
        ),
        ChintSelect(
            coordinator, entry,
            key="protocol_code", name="⚠️ 协议模式 (切645会断Modbus)",
            reg=REG_PROTOCOL, options=PROTOCOL_OPTIONS, by_code=PROTOCOL_BY_CODE,
        ),
    ])

class ChintSelect(CoordinatorEntity, SelectEntity):
    def __init__(self, coordinator, entry, key, name, reg, options, by_code):
        super().__init__(coordinator)
        self._key = key
        self._reg = reg
        self._options = options
        self._by_code = by_code
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_options = list(options.keys())
        # 高危写控制：归入配置分类并默认禁用，需要时在实体设置里手动启用。
        self._attr_entity_category = EntityCategory.CONFIG
        self._attr_entity_registry_enabled_default = False
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    @property
    def current_option(self) -> str | None:
        data = self.coordinator.data or {}
        code = data.get(self._key)
        if code is None:
            return None
        return self._by_code.get(code)

    async def async_select_option(self, option: str) -> None:
        val = self._options.get(option)
        if val is None:
            return
        if self._key == "baud_rate_code":
            _LOGGER.warning("⚠️ 正在将电表波特率改为 %s，请务必同步修改网关波特率，否则电表将断连！", option)
        elif self._key == "protocol_code":
            _LOGGER.warning("⚠️ 正在将电表协议改为 %s；切到 DL/T645 后本集成将无法读取数据！", option)
        await self.coordinator.async_write_register(self._reg, val)
        if self.coordinator.data is not None:
            self.coordinator.data[self._key] = val
        self.async_write_ha_state()
