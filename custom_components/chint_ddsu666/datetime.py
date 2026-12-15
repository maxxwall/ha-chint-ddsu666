"""Write-only meter clock for DDSU666 variants that expose an RTC.

Standard DDSU666 keeps 000EH~0010H reserved, so the entity is created only when
the coordinator actually decoded a valid time from those registers, or when the
user forces it on in the integration options.
"""

from __future__ import annotations

from datetime import datetime
import logging
from typing import Any

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CLOCK_ENCODING_BCD,
    CLOCK_MODE_AUTO,
    CLOCK_MODE_OFF,
    CONF_CLOCK_ENCODING,
    CONF_CLOCK_MODE,
    DOMAIN,
    REG_TIME_YEAR_MONTH,
    encode_clock,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: Any, entry: Any, async_add_entities) -> None:
    """Create the clock entity only when the meter really has an RTC."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    mode = entry.options.get(CONF_CLOCK_MODE, CLOCK_MODE_AUTO)
    if mode == CLOCK_MODE_OFF:
        return
    if mode == CLOCK_MODE_AUTO and not coordinator.features.get("clock"):
        return
    async_add_entities([ChintClock(coordinator, entry)])


class ChintClock(CoordinatorEntity, DateTimeEntity):
    """Configuration-only clock: writes 000EH~0010H, never polls them."""

    _attr_name = "设置电表时钟"
    _attr_icon = "mdi:clock-edit"
    # 写控制：归入配置分类并默认禁用，需要时在实体设置里手动启用。
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator, entry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_clock"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})
        self._configured: datetime | None = None

    @property
    def available(self) -> bool:
        """Writable even though the clock is not part of the polled data."""
        return self.coordinator.last_update_success

    @property
    def native_value(self) -> datetime | None:
        """Last configured value, falling back to the value read at setup."""
        if self._configured is not None:
            return self._configured
        return (self.coordinator.data or {}).get("clock")

    async def async_set_value(self, value: datetime) -> None:
        encoding = self._entry.options.get(CONF_CLOCK_ENCODING, CLOCK_ENCODING_BCD)
        registers = encode_clock(value, encoding)
        await self.coordinator.async_write_registers(REG_TIME_YEAR_MONTH, registers)
        self._configured = value
        if self.coordinator.data is not None:
            self.coordinator.data["clock"] = value
        self.async_write_ha_state()
        _LOGGER.info("电表时钟已设置为 %s（编码 %s）", value, encoding)
