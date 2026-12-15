"""为 Serial4 生成 Fabloom 绘图和布局输入，原生网表由 KiCad 独立回读。"""

import json
import sys
from pathlib import Path

from fabloom.adapters.kicad.author import Drawing
from fabloom.board import BoardPlan
from fabloom.checks import Mechanical
from fabloom.sourcing import Catalog

ROOT = Path(__file__).resolve().parent
HEADER = "Connector_PinHeader_2.54mm:PinHeader_1x{:02d}_P2.54mm_Vertical"
SOCKET = "Connector_PinSocket_2.54mm:PinSocket_1x20_P2.54mm_Vertical"
BRIDGE = "Jumper:SolderJumper-2_P1.3mm_Open_Pad1.0x1.5mm"


def xy(x, y):
    """将网格运算结果归一到原生工具使用的毫米精度。

    Args:
        x: 横坐标，单位为毫米。
        y: 纵坐标，单位为毫米。

    Returns:
        右下为正的坐标对。
    """
    return round(x, 5), round(y, 5)


def schematic(mechanical):
    """生成两排模块座、显示接口与四路独立保护电路。

    Args:
        mechanical: 含安装孔位置的机械契约。

    Returns:
        附带实体引脚验收表的单页绘图计划。
    """
    catalog = Catalog.model_validate_json((ROOT / "sourcing.json").read_bytes())
    properties = {
        ref: {"LCSC": code, "MPN": offer.mpn, "Manufacturer": offer.manufacturer}
        for code, offer in catalog.offers.items()
        for ref in offer.refs
    }
    parts, wires, notes, unused = [], [], [], []
    labels, nets = {}, {"GND": ["J7.1", "C1.2"], "+3V3": ["J2.16", "J7.2", "C1.1"]}

    def part(ref, symbol, value, footprint, x, y, angle=0, offset=(0, -5.08)):
        """添加实体、采购属性及水平字段。

        Args:
            ref: 实体位号。
            symbol: 官方库符号。
            value: 显示值。
            footprint: 官方封装。
            x: 原点横坐标，单位为毫米。
            y: 原点纵坐标，单位为毫米。
            angle: 逆时针旋转角度。
            offset: 两行字段中心相对原点的毫米偏移。
        """
        dx, dy = offset
        parts.append(
            dict(
                reference=ref,
                symbol=symbol,
                value=value,
                at=xy(x, y),
                angle=angle,
                footprint=footprint,
                properties=properties.get(ref, {}),
                fields={"Reference": xy(x + dx, y + dy - 1.27), "Value": xy(x + dx, y + dy + 1.27)},
            )
        )

    def power(name, x, y):
        """创建正常朝向的电源符号。

        Args:
            name: KiCad 电源名或驱动标识。
            x: 接入点横坐标，单位为毫米。
            y: 接入点纵坐标，单位为毫米。

        Returns:
            可接线的虚拟引脚标识。
        """
        ref = ("#FLG" if name == "PWR_FLAG" else "#PWR") + f"{len(parts) + 1:03}"
        parts.append(
            dict(
                reference=ref,
                symbol="power:" + name,
                value=name,
                at=xy(x, y),
                fields={"Value": xy(x, y + (4.2 if name == "GND" else -4.6))},
            )
        )
        return ref + ".1"

    def note(text, x, y, size=1.5):
        """放置原理图说明。

        Args:
            text: 注释正文。
            x: 起点横坐标，单位为毫米。
            y: 起点纵坐标，单位为毫米。
            size: 字高，单位为毫米。
        """
        notes.append(dict(text=text, at=xy(x, y), size=size, bold=size > 1.5))

    note("SERIAL4    /    W5500-EVB-Pico     +     4 x UART", 19.05, 17.78, 2.4)
    note("USB 5 V   |   500 mA max   |   shared GND", 19.05, 24.13)
    note("3.3 V CMOS    /    115200  8N1    /    TX links open by default", 142.24, 17.78, 2)
    note(
        "Host TX to RX, host RX to TX.    No RS-232 levels.    1 k series, ESD at header.",
        142.24,
        21.59,
    )
    signals = {"J1": {}, "J2": {11: "SDA", 12: "SCL"}}
    for i in range(4):
        signals["J1"][1 + 5 * i] = f"TX{i + 1}"
        signals["J1"][2 + 5 * i] = f"RX{i + 1}"
    for ref, x, bus, value, grounds in (
        ("J1", 57.15, 24.13, "EVB 1-20", [3, 8, 13, 18]),
        ("J2", 115.57, 80.01, "EVB 21-40", [3, 8, 13, 18]),
    ):
        part(ref, "Connector_Generic:Conn_01x20", value, SOCKET, x, 62.23, offset=(0, -29.21))
        spine = []
        for number in range(1, 21):
            y = 39.37 + (number - 1) * 2.54
            pin = f"{ref}.{number}"
            if number in grounds:
                nets["GND"].append(pin)
                spine.append(xy(bus, y))
                wires.append([pin, spine[-1]])
            elif number in signals[ref]:
                name = signals[ref][number]
                anchor = xy(x - 20.32, y)
                nets["/" + name] = [pin]
                labels[name] = [anchor]
                wires.append([anchor, pin])
            elif pin == "J2.16":
                wires.append([power("+3V3", 90.17, 76.2), xy(90.17, y), xy(101.6, y), pin])
                wires.append([xy(101.6, y), power("PWR_FLAG", 101.6, 76.2)])
            else:
                unused.append(pin)
        if ref == "J1":
            spine.insert(0, power("PWR_FLAG", bus, 36.83))
        wires.append([*spine, power("GND", bus, 92.71)])

    note("OLED    /    optional    /    3.3 V, 30 mA max", 19.05, 107.95, 2)
    part(
        "J7",
        "Connector_Generic:Conn_01x04",
        "SSD1306",
        HEADER.format(4),
        115.57,
        124.46,
        offset=(0, -8.89),
    )
    part(
        "C1", "Device:C", "100n", "Capacitor_SMD:C_0603_1608Metric", 53.34, 133.35, offset=(7.62, 0)
    )
    wires.extend(
        [
            [
                "J7.1",
                (34.29, 121.92),
                (34.29, 142.24),
                (53.34, 142.24),
                power("GND", 53.34, 146.05),
            ],
            ["C1.2", (53.34, 142.24)],
            ["J7.2", (53.34, 124.46), "C1.1"],
            [(53.34, 124.46), (53.34, 116.84), power("+3V3", 53.34, 114.3)],
        ]
    )
    for pin, name, y in (("J7.3", "SCL", 127), ("J7.4", "SDA", 129.54)):
        anchor = xy(87.63, y)
        labels[name].append(anchor)
        nets["/" + name].append(pin)
        wires.append([anchor, pin])
    note("I2C1    GP27 / GP26    |    0x3C    |    pull-ups on display", 19.05, 157.48)
    note("M2    /    2.2 mm NPTH", 19.05, 168.91, 1.8)
    for i, hole in enumerate(mechanical.holes, 1):
        part(
            f"H{i}",
            "Mechanical:MountingHole",
            f"{hole.diameter_mm}mm",
            "MountingHole:MountingHole_2.2mm_M2",
            i * 25.4,
            179.07,
            offset=(8.89, 0),
        )

    for i in range(4):
        n, y = i + 1, 34.29 + 33.02 * i
        jp, header = f"JP{n}", f"J{n + 2}"
        note(f"COM {n}     /     TCP {4000 + n}", 142.24, y - 7.62, 1.8)
        part(
            header,
            "Connector_Generic:Conn_01x03",
            f"COM{n}",
            HEADER.format(3),
            273.05,
            y + 2.54,
            offset=(0, -8.89),
        )
        part(jp, "Jumper:SolderJumper_2_Open", "TX ARM", BRIDGE, 180.34, y)
        tx = f"TX{n}"
        labels[tx].append(xy(142.24, y))
        wires.append([xy(142.24, y), jp + ".1"])
        nets["/" + tx].append(jp + ".1")
        wires.append([header + ".3", xy(262.89, y + 5.08), power("GND", 262.89, y + 10.16)])
        nets["GND"].append(header + ".3")
        for lane, direction in enumerate(("TX", "RX")):
            number = 2 * i + 1 + lane
            resistor, diode = f"R{number}", f"D{number}"
            row = y + 16.51 * lane
            part(resistor, "Device:R", "1k", "Resistor_SMD:R_0603_1608Metric", 200.66, row, 90)
            part(
                diode,
                "Device:D_Zener",
                "ESD3V3",
                "Diode_SMD:D_SOD-523",
                237.49,
                row + 5.08,
                270,
                (8.89, 0),
            )
            if lane:
                name = f"RX{n}"
                labels[name].append(xy(142.24, row))
                wires.append([xy(142.24, row), resistor + ".1"])
                nets["/" + name].append(resistor + ".1")
            else:
                wires.append([jp + ".2", resistor + ".1"])
                labels[f"EN{n}"] = [xy(187.96, row)]
                nets[f"/EN{n}"] = [jp + ".2", resistor + ".1"]
            name = f"COM{n}_{direction}"
            pin = f"{header}.{lane + 1}"
            labels[name] = [xy(209.55, row)]
            nets["/" + name] = [resistor + ".2", diode + ".1", pin]
            corner = [xy(255.27, row), xy(255.27, y + 2.54)] if lane else []
            wires.extend(
                [
                    [resistor + ".2", xy(237.49, row), *corner, pin],
                    [xy(237.49, row), diode + ".1"],
                    [diode + ".2", power("GND", 237.49, row + 10.16)],
                ]
            )
            nets["GND"].append(diode + ".2")
    return Drawing(
        parts=parts, wires=wires, notes=notes, nets=nets, labels=labels, no_connect=unused
    )


def board(mechanical):
    """从插座锚点向外连接四路，底面保留连续地平面。

    Args:
        mechanical: 已固定的孔位和接口锚点。

    Returns:
        仅包含顶面走线、回流过孔和装配丝印的建板计划。
    """
    place = {ref: {"at": xy(a.x_mm, a.y_mm)} for ref, a in mechanical.anchors.items()}
    place["J2"]["angle"] = 180
    for i, hole in enumerate(mechanical.holes, 1):
        place[f"H{i}"] = {"at": xy(hole.x_mm, hole.y_mm)}
    marks, traces, vias = [], [], []

    def mark(text, x, y):
        """添加顶面丝印。

        Args:
            text: 接线或装配标记。
            x: 中心横坐标，单位为毫米。
            y: 中心纵坐标，单位为毫米。
        """
        marks.append(dict(text=text, at=xy(x, y)))

    def trace(net, *nodes, width=0.2):
        """按顺序经焊盘中心走线。

        Args:
            net: 原生网名。
            *nodes: 焊盘或毫米控制点。
            width: 毫米线宽，信号为 0.2，电源和地为 0.51。
        """
        traces.append(dict(net=net, nodes=nodes, width_mm=width))

    for i in range(4):
        n = i + 1
        header, jp = f"J{n + 2}", f"JP{n}"
        y = mechanical.anchors[header].y_mm
        place[jp].update(angle=180, label=(0, 2.6))
        mark(f"COM{n}   {4000 + n}", 7.5, y - 4.5)
        mark("TX", 6.35, y)
        mark("RX", 6.35, y + 2.54)
        mark("GND", 6.35, y + 5.08)
        trace(f"/TX{n}", f"J1.{1 + 5 * i}", jp + ".1")
        for lane, direction in enumerate(("TX", "RX")):
            number = 2 * i + lane + 1
            resistor, diode = f"R{number}", f"D{number}"
            row = y + lane * 2.54
            sign = 1 if lane else -1
            place[resistor] = dict(at=xy(16, row), angle=180, label=(0, sign * 1.95))
            place[diode] = dict(at=xy(10, row + sign * 0.7), angle=-90 * sign, label=(2.45, 0))
            trace(f"/COM{n}_{direction}", f"{header}.{lane + 1}", diode + ".1", resistor + ".2")
            if lane:
                trace(f"/RX{n}", f"J1.{2 + 5 * i}", resistor + ".1")
            else:
                trace(f"/EN{n}", jp + ".2", resistor + ".1")
            vias.append(xy(10, row + sign * 2.6))
            trace("GND", diode + ".2", vias[-1], width=0.51)

    place["C1"] = dict(at=xy(56.5, 19.545), angle=90, label=(-2.3, -1.6))
    trace("+3V3", "J2.16", (55.4, 20.32), "C1.1", "J7.2", width=0.51)
    trace("GND", "C1.2", (57.49, 17.78), "J7.1", width=0.51)
    trace("/SCL", "J2.12", "J7.3")
    trace("/SDA", "J2.11", "J7.4")
    for i, text in enumerate(("GND", "3V3", "SCL", "SDA")):
        mark(text, 51.5, 17.78 + 2.54 * i)
    mark("J7 OLED", 55, 14.5)
    mark("USB  5V", 38.89, 3)
    mark("1", 33, 2.54)
    mark("40", 44.4, 2.54)
    mark("J1", 33, 8)
    mark("J2", 44.5, 8)
    mark("W5500-EVB-Pico", 38.89, 26)
    mark("RJ45", 38.89, 54)
    mark("TX ARM", 23, 48.5)
    mark("JP1-4 OPEN = RX ONLY", 18, 52.5)
    mark("SERIAL4  v0.1   /   3V3 UART", 20, 56.2)
    mark("I2C  3V3", 55, 30)
    mark("30mA MAX", 55, 32.3)
    return BoardPlan(
        create=True, place=place, marks=marks, traces=traces, vias={"GND": vias}, plane="GND"
    )


def generate(destination):
    """写入可直接用于 draw 和 revise-board 的两份输入。

    Args:
        destination: 专用的临时输出目录。

    Raises:
        FileExistsError: 输出目录已存在，阻止覆盖前次候选。
    """
    mechanical = Mechanical.model_validate_json((ROOT / "contracts/mechanical.json").read_bytes())
    destination.mkdir(parents=True, exist_ok=False)
    for name, plan in (("drawing", schematic(mechanical)), ("board", board(mechanical))):
        text = json.dumps(plan.model_dump(exclude_defaults=True), ensure_ascii=False, indent=2)
        (destination / f"{name}.json").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
