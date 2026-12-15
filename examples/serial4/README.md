# Serial4 单机四路串口服务器

板上使用 W5500-EVB-Pico、四个独立的 3.3 V 串口和一个可选屏接口。各通道分别映射 TCP 4001 至 4004。远端使用 Raw TCP 终端自行记录，可同时打开四路。未连接时板端丢弃串口输入。

## 装配与接线

1. 打开 [KiCad 工程](hardware/serial4.kicad_pro)，核对 [原理图](audit/revision/schematic/serial4.png)、[正面](audit/revision/front/front.png) 和 [底面](audit/revision/back/back.png)。按[复核步骤](#复核)从原生工程生成 Gerber、钻孔、BOM 和装配坐标。另购带公排针的 W5500-EVB-Pico，USB 朝板上沿，RJ45 朝下。JP1 至 JP4 保持开路。
2. 先确认服务器各路为 **3.3 V CMOS UART**。J3 至 J6 的方焊盘起依次是载板 TX、RX、GND。只读时服务器 TX 接 RX，地接地。合并排针依服务器手册拆分。RS-232、RS-485 和其他电平需要外置转换。单根 USB 枚举多个 COM 需要 USB 主机及对应驱动。
3. 选装 J7 外接屏时，按 GND、3V3、SCL、SDA 逐线连接带上拉的 0.91 英寸 SSD1306，128×32，地址 0x3C，3.3 V 供电。屏上显示 IP、端口和在线通道。选用带上电复位电路、工作电流不超过 30 mA 的模块。
4. 使用独立 USB 电源，先让载板上电再接服务器信号，拆线顺序相反。四路默认为 115200 8N1。远端回发需要断电闭合对应焊桥，并在 [main.py](firmware/main.py) 中逐路设置 `ALLOW_TX`。详细端口和接线见 [通信协议](contracts/protocol.md)。

## 固件

按住 BOOTSEL 接入 USB，把 [W5500-EVB-Pico 专用 MicroPython v1.29.0](https://micropython.org/resources/firmware/W5500_EVB_PICO-20260824-v1.29.0.uf2) 拖入 RPI-RP2 盘。官方 UF2 的 SHA-256 为 `642db4f77205b483d70b334d408f80ebb60328a3da24f2a95ef9c44ad51b7637`。在仓库根目录执行以下命令，`COM8` 换为模块实际的 USB 端口。

```powershell
uvx mpremote connect COM8 fs cp examples/serial4/firmware/bridge.py examples/serial4/firmware/ports.py examples/serial4/firmware/display.py examples/serial4/firmware/main.py :/
uvx mpremote connect COM8 reset
```

默认 DHCP。需要固定地址时，写入 `STATIC_IPV4` 四元组并重新上传。无屏时从 DHCP 租约或启动时的 USB 控制台查看 IP。接入受控运维网后用终端打开对应端口，在服务器开机前开启远端记录。协议为明文原始字节，每路只接受一位客户端。

## 成本

按 [2026-12-15 的目录快照](sourcing.json) 以美元单价平推，基础版省装 J7、C1，若后期需要加屏可保留接口。成品模块、屏幕、线束、板费、贴装、扩展料上料费和税运另计。

| 载板装配 | 单块 | 5 块 | 100 块 |
| --- | ---: | ---: | ---: |
| 基础版 | 1.0032 | 5.0160 | 100.3200 |
| 含 J7、C1 的制造 BOM | 1.0295 | 5.1475 | 102.9500 |

建议保留屏幕接口，每块增加 0.0263 美元。屏幕可在多块调试板之间复用。两排母合计 0.5988 美元，方便单独更换网口模块。主控模块和屏幕的在售价格待询。

## 复核

查看 [离线装配报告](audit/report.html) 和 [验收项目](qualification.json)。在仓库根目录运行以下命令。`manufacture` 需要 KiCad 10 和一个新目录。已有 `production` 目录时，直接用 `verify-release` 复验。重新绘图时，先将 `product.json`、`contracts` 和 `sourcing.json` 复制到独立空工程，使用 `build.py` 生成的 `drawing.json` 执行 `fabloom draw --sync-board`，随后用 `board.json` 执行 `fabloom revise-board`。

```powershell
uv run python examples/serial4/build.py .work/serial4-plans
uv run fabloom manufacture examples/serial4 examples/serial4/production --quantity 5
uv run fabloom verify-release examples/serial4 examples/serial4/production
uv run fabloom simulate examples/serial4 uart
uv run pytest -q tests/test_serial4.py
uv run fabloom assess examples/serial4
```

实板到位后，按 [规格](spec.md) 和 [设计依据](decisions.md) 复核机械配合、端口电平、满载误码、屏幕电流、上下电及放电残压。`assess` 会在提供本版本实测记录前报告缺项。
