import asyncio
import logging
import struct
from datetime import timedelta
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .const import *
from .helpers import async_close_client, create_client

_LOGGER = logging.getLogger(__name__)

# 运行期首帧丢失重试（DDSD1352 方案）：连接/超时/整块无响应时重建客户端重试一次。
_FIRST_FRAME_RETRY_DELAY = 0.3

def parse_float(registers):
    """将 2 个 16 位寄存器解析为 32 位浮点数 (默认 ABCD 字节序)"""
    if len(registers) < 2:
        return None
    packed = (registers[0] << 16) | registers[1]
    return struct.unpack('>f', struct.pack('>I', packed))[0]

class ChintDDSU666Coordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        # Build the right client for TCP / serial server / local serial.
        self._entry_data = entry.data  # 保存原始配置，供首帧重试时重建客户端
        self.client = create_client(entry.data)
        self.slave = int(entry.data.get(CONF_SLAVE, DEFAULT_SLAVE))

        interval_ms = entry.options.get("scan_interval_ms", DEFAULT_SCAN_INTERVAL_MS)
        self.write_function_code = int(
            entry.options.get("write_function_code", DEFAULT_WRITE_FUNCTION_CODE)
        )

        # 运行时能力表：标准 DDSU666 的 000EH~0010H 是保留地址，只有带 RTC 的
        # 变体才有效，因此只在首次刷新时探测一次，避免每轮轮询都吃一次超时。
        self.features: dict[str, bool] = {"clock": False}
        self._features_probed = False
        self.clock_encoding = entry.options.get(
            CONF_CLOCK_ENCODING, CLOCK_ENCODING_BCD
        )

        super().__init__(
            hass, _LOGGER, name=DOMAIN, update_interval=timedelta(milliseconds=interval_ms)
        )

    async def async_write_register(self, address, value):
        """按配置的功能码写入单个寄存器。

        DDSU666 实测：FC06(write_register) 对清零/变比等无效，需用 FC16。
        FC16 对应 pymodbus 的 write_registers(address, [value], ...)。
        """
        if self.write_function_code == 16:
            kwargs = call_kwargs(
                self.slave, method="write_registers", values=[int(value)]
            )
            return await self.client.write_registers(address, **kwargs)
        kwargs = call_kwargs(
            self.slave, method="write_register", value=int(value)
        )
        return await self.client.write_register(address, **kwargs)

    async def async_write_registers(self, address, values):
        """一次写多个连续寄存器（FC16），用于时钟这类跨 3 个寄存器的写入。"""
        kwargs = call_kwargs(
            self.slave, method="write_registers", values=[int(v) for v in values]
        )
        return await self.client.write_registers(address, **kwargs)

    async def _async_probe_clock(self, data) -> bool:
        """探测 000EH~0010H 是否为有效时钟寄存器。

        标准表这三个地址是保留区，读请求会被静默丢弃直到超时；带 RTC 的变体
        会返回可解析的时间。只有解出合法 datetime 才认为支持，避免误判。
        """
        try:
            res = await self.client.read_holding_registers(
                REG_TIME_YEAR_MONTH, **call_kwargs(self.slave, count=3)
            )
        except Exception as err:
            _LOGGER.debug("时钟寄存器读取失败（标准表无 RTC 属正常）: %s", err)
            return False
        if res.isError() or len(res.registers) < 3:
            return False
        decoded = decode_clock(res.registers, self.clock_encoding)
        if decoded is None:
            _LOGGER.debug("000EH~0010H 读回 %s，但不构成合法时间", res.registers)
            return False
        data["clock"] = decoded
        _LOGGER.info("检测到电表时钟寄存器，当前时间 %s", decoded)
        return True

    async def _async_update_data(self):
        """轮询一次；遇到连接/超时/整块无响应时重建客户端重试一次。

        与 DDSD1352 运行期方案一致：首帧丢失常见于网关连接建立、串口从空闲
        唤醒或设备重启后的第一帧。重建 client（新 socket）再读，才能覆盖网关
        侧的首帧丢失；在同一坏连接上重试无效。不区分本地串口 / 串口转 TCP /
        Modbus TCP，只要连接失败或无有效数据块就重试。
        """
        try:
            return await self._async_poll_once()
        except Exception as err:  # pylint: disable=broad-exception-caught
            # pymodbus 的超时/连接异常类型随版本变化（ModbusIOException 等），
            # 统一捕获任何失败并重建连接重试，避免漏掉某些异常类型导致不重试。
            _LOGGER.debug(
                "%s: 轮询无响应 %s（疑似首帧丢失），%.0fms 后重建连接重试",
                self.name, err, _FIRST_FRAME_RETRY_DELAY * 1000,
            )
            # 关闭旧连接并新建客户端，确保重试走的是全新 socket。
            await async_close_client(self.hass, self.client)
            self.client = create_client(self._entry_data)
            await asyncio.sleep(_FIRST_FRAME_RETRY_DELAY)
            try:
                return await self._async_poll_once()
            except Exception as retry_err:  # pylint: disable=broad-exception-caught
                raise UpdateFailed(f"电能表无响应: {retry_err}") from retry_err

    async def _async_poll_once(self):
        if not self.client.connected:
            await self.client.connect()

        if not self.client.connected:
            raise UpdateFailed("无法连接到 Modbus 网关")

        data = {}
        try:
            # 读取瞬时数据 (0x2000 - 0x200F，共16个寄存器)
            res1 = await self.client.read_holding_registers(
                REG_VOLTAGE, **call_kwargs(self.slave, count=16)
            )
            if not res1.isError():
                data["voltage"] = parse_float(res1.registers[0:2])
                data["current"] = parse_float(res1.registers[2:4])
                data["power"] = parse_float(res1.registers[4:6])
                data["reactive_power"] = parse_float(res1.registers[6:8])
                data["apparent_power"] = parse_float(res1.registers[8:10])
                data["power_factor"] = parse_float(res1.registers[10:12])
                data["frequency"] = parse_float(res1.registers[14:16])

            # 读取电能 (0x4000)
            res2 = await self.client.read_holding_registers(
                REG_TOTAL_ENERGY, **call_kwargs(self.slave, count=2)
            )
            if not res2.isError():
                data["total_energy"] = parse_float(res2.registers)

            # 关键数据块全部无响应 → 交给外层重建连接重试（首帧丢失兜底）
            if data.get("voltage") is None and data.get("total_energy") is None:
                raise UpdateFailed("瞬时数据与电能块均无响应")

            # 读取变比配置 (兼容新老款)
            try:
                res3 = await self.client.read_holding_registers(
                    REG_URAT, **call_kwargs(self.slave, count=2)
                )
                if not res3.isError() and len(res3.registers) >= 2:
                    v_ratio = res3.registers[0] / 10.0
                    i_ratio = res3.registers[1]
                    # 容错：如果是 2020/2016 老款，可能返回 0，此时强制给 1.0
                    data["voltage_ratio"] = v_ratio if v_ratio > 0 else 1.0
                    data["current_ratio"] = i_ratio if i_ratio > 0 else 1
                else:
                    data["voltage_ratio"] = 1.0
                    data["current_ratio"] = 1
            except Exception:
                # 如果该寄存器不被支持，直接给默认值 1
                data["voltage_ratio"] = 1.0
                data["current_ratio"] = 1

            # 读取编程参数块 (0x0001~0x000D)：软件版本 / 协议 / 地址 / 波特率 / 开关量输出。
            # 一次性读 13 个寄存器，减少往返；老款不支持的寄存器值为 0，忽略即可。
            try:
                cfg = await self.client.read_holding_registers(
                    REG_REV, **call_kwargs(self.slave, count=13)
                )
                if not cfg.isError() and len(cfg.registers) >= 13:
                    r = cfg.registers
                    data["software_version"] = r[0]                 # 0001H 软件版本
                    data["protocol_code"] = r[4]                    # 0005H 协议切换
                    data["comm_address"] = r[5]                     # 0006H 通信地址
                    data["baud_rate_code"] = r[11]                  # 000CH 波特率
                    data["switch_out"] = r[12]                      # 000DH 开关量输出
            except Exception:
                pass

            # 首次刷新时探测一次可选时钟寄存器（带 RTC 的变体才有）
            if not self._features_probed:
                self._features_probed = True
                self.features["clock"] = await self._async_probe_clock(data)

            return data
        except UpdateFailed:
            raise
        except Exception as err:
            raise UpdateFailed(f"Modbus 通信错误: {err}")

    async def async_close(self) -> None:
        """Close the underlying Modbus connection (serial / TCP)."""
        await async_close_client(self.hass, self.client)
