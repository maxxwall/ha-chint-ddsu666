# 正泰 DDSU666 单相电子式电能表 Home Assistant 集成

通过 Modbus 读取正泰 DDSU666 导轨式单相电能表的本地集成，**无需云端**。

支持读取数据（电压、电流、功率、电能等），并提供电能清零、电压/电流变比、通信波特率、电表时钟等底层参数的写入能力。

## 功能

| 功能 | 支持 |
|---|---|
| 电压 / 电流 | ✅ |
| 有功 / 无功 / 视在功率 | ✅ |
| 功率因数 / 电网频率 | ✅ |
| 总有功电能（累计） | ✅ |
| 软件版本 / 通信地址 / 协议模式 / 开关量输出（只读回显 sensor） | ✅ |
| 电能清零（button） | ✅ ⚠️ 高危 |
| 电压 / 电流变比设置（number） | ✅ ⚠️ 慎改 |
| 通信地址设置（number，1-247） | ✅ ⚠️ 慎改 |
| 开关量输出设置（number，000DH） | ✅ ⚠️ 慎改 |
| 通信波特率设置（select） | ✅ ⚠️ 慎改 |
| 协议切换（select，Modbus-RTU / DL-T645） | ✅ ⚠️ 高危，切 645 会断 Modbus |
| 电表时钟设置（datetime，自动探测带 RTC 机型） | ✅ 可选 |
| 加载平台 | sensor / number / select / button / datetime |

> ⚠️ **高危操作警告**：修改变比 / 通信地址 / 开关量 / 波特率 / 协议或执行电能清零属于向电表写入底层参数。写错参数可能导致计费错误、通讯断连甚至损坏通信模块。修改波特率或地址后必须同步修改网关侧设置，否则彻底失联；切到 DL/T645 协议后本集成（依赖 Modbus）将无法读取数据。请务必谨慎。

## 安装

### 一键加入商店（Home Assistant 2026.12 及以上）

[![一键添加到 Home Assistant 商店](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=maxxwall&repository=ha-chint-ddsu666&category=integration)

Home Assistant **2026.11 起内置 Marketplace（商店），已取代 HACS**。点击上方徽章可直接跳转到你的 HA 实例，把本仓库加入商店并安装：

1. 点击徽章 → 确认把 `maxxwall/ha-chint-ddsu666` 添加到商店
2. 进入 **设置 → Marketplace**，找到 **Chint DDSU666 Energy Meter**，点「安装」
3. 若提示重启则重启 Home Assistant；多数情况安装完会直接弹出配置向导
4. 若未弹出，到 **设置 → 设备与服务 → 添加集成**，搜索「DDSU666」

> 手动方式：设置 → Marketplace → 右上角「从链接添加」，填入 `https://github.com/maxxwall/ha-chint-ddsu666`，类别选「集成」。

### HACS（Home Assistant 2026.10 及更早）

1. HACS → 集成 → 右上角 ⋮ → 自定义存储库
2. 填入 `https://github.com/maxxwall/ha-chint-ddsu666`，类别选「集成」
3. 安装后重启 Home Assistant
4. 设置 → 设备与服务 → 添加集成 → 搜索「DDSU666」

### 手动安装

把本仓库 `custom_components/chint_ddsu666/` 复制到 HA 配置目录的 `custom_components/`，重启 Home Assistant。

依赖：`pymodbus>=3.5.0`（HA 会自动安装）。

## 配置

添加集成时选择连接方式：

- **Modbus TCP / 协议网关** — 网关侧设为 TCP Server，由网关把 RTU 帧转换为 Modbus TCP
- **串口服务器 (RTU over TCP)** — 网关设为 TCP Server + 透明传输，RS485 字节原样透传（不支持 RFC 2217）；波特率/校验位/停止位由网关自身决定
- **本地串口 (RS485)** — 直接连接串口，可设波特率（默认 9600）、校验位（默认 N）、停止位、从站地址（默认 1）

添加时会探测电表寄存器验证连接。**探测带首帧重试**：每轮都重建 Modbus 连接（新 socket），而不是在同一坏连接上反复读，规避 USB-RS485 / 串口服务器 / Modbus TCP 网关首帧丢失或拒连导致的误报，一次提交即可添加。运行期轮询遇连接失败也会重建连接重试一次。

### 容器 / Docker 注意事项

本地串口方式下，若 HA 运行在容器内，必须把串口设备映射进容器并加入 `dialout` 组：

```yaml
# docker-compose.yml
services:
  homeassistant:
    devices:
      - /dev/ttyUSB0:/dev/ttyUSB0
    group_add:
      - dialout
```

改完需**重建容器**（`docker compose down && up -d`），单纯 restart 不会应用新的设备映射。

## 选项

轮询间隔（毫秒，默认 1000，下限放宽到 100ms）、请求超时（秒）、写寄存器功能码（默认 FC16，DDSU666 实测清零/变比写入需用 0x10）、时钟实体模式（自动探测 / 强制启用 / 禁用）与编码方式（BCD / 十六进制），均可在集成选项中调整。

## 寄存器参考

基于正泰 DDSU666 说明书（2016 / 2023 版）：

- 数据区：电压 `0000H` 起（Float，2 words）、电流 `0002H`、有功功率 `0004H`、无功 `0006H`、视在 `0008H`、功率因数 `000AH`、频率 `000EH`、总有功电能 `4000H`
- 编程区：软件版本 `0000H`、电能清零 `0002H`、协议 `0005H`、通信地址 `0006H`、电压/电流变比 `0007H`/`0008H`、波特率 `000CH`、时钟 `000EH`~`0010H`（部分新款机型）
- 写寄存器：DDSU666 实测需用 **功能码 16 (0x10)**，FC06 对清零等无效

> 标准 DDSU666 的 `000DH`~`0010H` 标为保留地址、无 RTC；带 RTC 的新款机型会被自动识别并创建时钟实体。

## 版本

- `1.0.0` — 初始版本

## 生成说明

本集成由 **DeepSeek** 与 **WorkBuddy** 协作生成。
