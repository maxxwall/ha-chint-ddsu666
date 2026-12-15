"""Config flow for the Chint DDSU666 integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any, override

import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_DEVICE, CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SerialPortSelector,
    TextSelector,
)

from .const import (
    BAUD_OPTIONS,
    CLOCK_ENCODING_BCD,
    CLOCK_ENCODING_HEX,
    CLOCK_MODE_AUTO,
    CLOCK_MODE_OFF,
    CLOCK_MODE_ON,
    CONF_BAUDRATE,
    CONF_CLOCK_ENCODING,
    CONF_CLOCK_MODE,
    CONF_LINK_TYPE,
    CONF_PARITY,
    CONF_SLAVE,
    CONF_STOPBITS,
    CONF_TIMEOUT,
    DEFAULT_BAUDRATE,
    DEFAULT_PARITY,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL_MS,
    DEFAULT_SERIAL_TCP_PORT,
    DEFAULT_SLAVE,
    DEFAULT_STOPBITS,
    DEFAULT_TIMEOUT,
    DEFAULT_WRITE_FUNCTION_CODE,
    DOMAIN,
    LINK_SERIAL,
    LINK_SERIAL_TCP,
    LINK_TCP,
    PARITY_OPTIONS,
    REG_VOLTAGE,
    STOPBITS_OPTIONS,
    WRITE_FUNCTION_OPTIONS,
    call_kwargs,
)
from .helpers import async_close_client, create_client, endpoint_id

_LOGGER = logging.getLogger(__name__)

# SelectSelectorConfig validates options with a list schema in HA 2026.12;
# a tuple raises at selector construction and prevents the form from opening.
BAUD_SELECT = [
    SelectOptionDict(value=str(value), label=str(value)) for value in BAUD_OPTIONS
]
PARITY_LABELS = {"N": "无校验 (N)", "E": "偶校验 (E)", "O": "奇校验 (O)"}
PARITY_SELECT = [
    SelectOptionDict(value=value, label=PARITY_LABELS[value]) for value in PARITY_OPTIONS
]
STOPBITS_SELECT = [
    SelectOptionDict(value=str(value), label=str(value)) for value in STOPBITS_OPTIONS
]
FUNCTION_SELECT = [
    SelectOptionDict(value=str(code), label=label)
    for code, label in WRITE_FUNCTION_OPTIONS.items()
]
CLOCK_MODE_SELECT = [
    SelectOptionDict(value=CLOCK_MODE_AUTO, label="自动探测（推荐）"),
    SelectOptionDict(value=CLOCK_MODE_ON, label="强制启用"),
    SelectOptionDict(value=CLOCK_MODE_OFF, label="禁用"),
]
CLOCK_ENCODING_SELECT = [
    SelectOptionDict(value=CLOCK_ENCODING_BCD, label="BCD 编码（多数电表）"),
    SelectOptionDict(value=CLOCK_ENCODING_HEX, label="十六进制编码"),
]


def _slave_field() -> Any:
    return probatio.All(
        NumberSelector(
            NumberSelectorConfig(mode=NumberSelectorMode.BOX, min=1, max=247, step=1)
        ),
        probatio.Coerce(int),
    )


def _port_field() -> Any:
    return probatio.All(
        NumberSelector(
            NumberSelectorConfig(
                mode=NumberSelectorMode.BOX, min=1, max=65535, step=1
            )
        ),
        probatio.Coerce(int),
    )


def _slave_field_block(schema: dict[Any, Any]) -> None:
    """Slave id, shared by all three link types."""
    schema[probatio.Required(CONF_SLAVE, default=DEFAULT_SLAVE)] = _slave_field()


def _serial_byte_fields(schema: dict[Any, Any]) -> None:
    """RS485 byte parameters: only meaningful for a real local serial port.

    In the serial-server (RTU over TCP) case the gateway forwards bytes as-is
    and owns the baud rate / parity / stop bits, so exposing them in that form
    would only mislead the user.
    """
    schema[probatio.Required(CONF_BAUDRATE, default=str(DEFAULT_BAUDRATE))] = probatio.All(
        SelectSelector(SelectSelectorConfig(options=BAUD_SELECT)),
        probatio.Coerce(int),
    )
    schema[probatio.Required(CONF_PARITY, default=DEFAULT_PARITY)] = SelectSelector(
        SelectSelectorConfig(options=PARITY_SELECT)
    )
    schema[probatio.Required(CONF_STOPBITS, default=str(DEFAULT_STOPBITS))] = probatio.All(
        SelectSelector(SelectSelectorConfig(options=STOPBITS_SELECT)),
        probatio.Coerce(int),
    )


def _tcp_schema() -> probatio.Schema:
    return probatio.Schema(
        {
            probatio.Required(CONF_NAME, default="正泰 DDSU666 单相电子式电能表"): TextSelector(),
            probatio.Required(CONF_HOST): TextSelector(),
            probatio.Required(CONF_PORT, default=DEFAULT_PORT): _port_field(),
            probatio.Required(CONF_SLAVE, default=DEFAULT_SLAVE): _slave_field(),
        }
    )


def _serial_tcp_schema() -> probatio.Schema:
    schema: dict[Any, Any] = {
        probatio.Required(CONF_NAME, default="正泰 DDSU666 单相电子式电能表"): TextSelector(),
        probatio.Required(CONF_HOST): TextSelector(),
        probatio.Required(CONF_PORT, default=DEFAULT_SERIAL_TCP_PORT): _port_field(),
    }
    _slave_field_block(schema)
    return probatio.Schema(schema)


def _serial_schema() -> probatio.Schema:
    schema: dict[Any, Any] = {
        probatio.Required(CONF_NAME, default="正泰 DDSU666 单相电子式电能表"): TextSelector(),
        probatio.Required(CONF_DEVICE): SerialPortSelector(),
    }
    _serial_byte_fields(schema)
    _slave_field_block(schema)
    return probatio.Schema(schema)


def _schema_for(link_type: str) -> probatio.Schema:
    if link_type == LINK_SERIAL:
        return _serial_schema()
    if link_type == LINK_SERIAL_TCP:
        return _serial_tcp_schema()
    return _tcp_schema()


async def _async_probe(hass: Any, data: Mapping[str, Any]) -> None:
    """Open the link and read one known register to validate the settings."""
    client = create_client(data)
    try:
        if not await client.connect():
            raise HomeAssistantError("无法建立连接")
        slave = int(data.get(CONF_SLAVE, DEFAULT_SLAVE))
        result = await client.read_holding_registers(
            REG_VOLTAGE, **call_kwargs(slave, count=2)
        )
        if result.isError() or len(result.registers) < 2:
            raise HomeAssistantError("电表未返回有效数据")
    except HomeAssistantError:
        raise
    except Exception as err:  # pylint: disable=broad-exception-caught
        raise HomeAssistantError(f"探测电表失败: {err}") from err
    finally:
        # pyserial 的 socket:// 后端在 close() 里 sleep 0.3s，必须放到 executor，
        # 否则 HA 会判定为事件循环阻塞调用并抛 RuntimeError（掩盖真实错误）。
        await async_close_client(hass, client)


def _stringify_select_values(data: Mapping[str, Any]) -> dict[str, Any]:
    """Convert numeric select values back to strings for suggested values."""
    suggested = dict(data)
    for key in (CONF_BAUDRATE, CONF_STOPBITS):
        if key in suggested:
            suggested[key] = str(suggested[key])
    if "write_function_code" in suggested:
        suggested["write_function_code"] = str(suggested["write_function_code"])
    return suggested


class ChintDDSU666ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the DDSU666 setup flow."""

    VERSION = 1

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask how the meter is connected."""
        return self.async_show_menu(
            step_id="user",
            menu_options=[LINK_TCP, LINK_SERIAL_TCP, LINK_SERIAL],
        )

    async def async_step_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Modbus TCP / protocol gateway."""
        return await self._async_step_link(LINK_TCP, user_input)

    async def async_step_serial_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """RTU over TCP (serial server)."""
        return await self._async_step_link(LINK_SERIAL_TCP, user_input)

    async def async_step_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Local serial port."""
        return await self._async_step_link(LINK_SERIAL, user_input)

    async def _async_step_link(
        self, link_type: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {CONF_LINK_TYPE: link_type, **user_input}
            try:
                await _async_probe(self.hass, data)
            except HomeAssistantError:
                errors["base"] = "cannot_connect"
            else:
                unique_id = f"{endpoint_id(data)}:{data.get(CONF_SLAVE, DEFAULT_SLAVE)}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=data[CONF_NAME],
                    data=data,
                    options={
                        "scan_interval_ms": DEFAULT_SCAN_INTERVAL_MS,
                        "write_function_code": DEFAULT_WRITE_FUNCTION_CODE,
                        CONF_TIMEOUT: DEFAULT_TIMEOUT,
                        CONF_CLOCK_MODE: CLOCK_MODE_AUTO,
                        CONF_CLOCK_ENCODING: CLOCK_ENCODING_BCD,
                    },
                )

        return self.async_show_form(
            step_id=link_type,
            data_schema=_schema_for(link_type),
            errors=errors,
        )

    @override
    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the connection settings of an existing entry."""
        entry = self._get_reconfigure_entry()
        link_type = entry.data.get(CONF_LINK_TYPE, LINK_TCP)
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {CONF_LINK_TYPE: link_type, **user_input}
            try:
                await _async_probe(self.hass, data)
            except HomeAssistantError:
                errors["base"] = "cannot_connect"
            else:
                unique_id = f"{endpoint_id(data)}:{data.get(CONF_SLAVE, DEFAULT_SLAVE)}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(entry, data=data)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _schema_for(link_type), _stringify_select_values(entry.data)
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: Any) -> OptionsFlow:
        """Return the options flow."""
        return ChintDDSU666OptionsFlow()


class ChintDDSU666OptionsFlow(OptionsFlow):
    """Polling and write-behaviour options."""

    @override
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options form."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        entry = self.config_entry
        schema = probatio.Schema(
            {
                probatio.Required(
                    "scan_interval_ms", default=DEFAULT_SCAN_INTERVAL_MS
                ): probatio.All(
                    NumberSelector(
                        NumberSelectorConfig(
                            mode=NumberSelectorMode.BOX, min=500, max=60000, step=100
                        )
                    ),
                    probatio.Coerce(int),
                ),
                probatio.Required(CONF_TIMEOUT, default=DEFAULT_TIMEOUT): probatio.All(
                    NumberSelector(
                        NumberSelectorConfig(
                            mode=NumberSelectorMode.BOX, min=1, max=30, step=0.5
                        )
                    ),
                    probatio.Coerce(float),
                ),
                probatio.Required(
                    "write_function_code", default=str(DEFAULT_WRITE_FUNCTION_CODE)
                ): probatio.All(
                    SelectSelector(SelectSelectorConfig(options=FUNCTION_SELECT)),
                    probatio.Coerce(int),
                ),
                probatio.Required(
                    CONF_CLOCK_MODE, default=CLOCK_MODE_AUTO
                ): SelectSelector(SelectSelectorConfig(options=CLOCK_MODE_SELECT)),
                probatio.Required(
                    CONF_CLOCK_ENCODING, default=CLOCK_ENCODING_BCD
                ): SelectSelector(SelectSelectorConfig(options=CLOCK_ENCODING_SELECT)),
            }
        )
        current = {
            "scan_interval_ms": entry.options.get(
                "scan_interval_ms", DEFAULT_SCAN_INTERVAL_MS
            ),
            CONF_TIMEOUT: entry.options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
            "write_function_code": str(
                entry.options.get("write_function_code", DEFAULT_WRITE_FUNCTION_CODE)
            ),
            CONF_CLOCK_MODE: entry.options.get(CONF_CLOCK_MODE, CLOCK_MODE_AUTO),
            CONF_CLOCK_ENCODING: entry.options.get(
                CONF_CLOCK_ENCODING, CLOCK_ENCODING_BCD
            ),
        }
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, current),
        )
