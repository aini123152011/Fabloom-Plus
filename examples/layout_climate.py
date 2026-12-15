"""用 KiCad 10 的 pcbnew 生成双层气候采集板，保留可编辑走线与铜区。"""

import argparse
import json
from pathlib import Path

import pcbnew as pcb
from layout_vbus import lettering, outline, point

Point = tuple[float, float]


def place(board: pcb.BOARD, usb_x: float) -> None:
    """按接口中心、射频净空和热源位置放置单面器件。

    Args:
        board: 已从原理图同步的空白 PCB。
        usb_x: USB-C 中心距左边缘的毫米数。

    Raises:
        ValueError: 封装集合或网络与已核验的原理图不同。
    """
    # 板框坐标向右、向下为正，第三列是 KiCad 逆时针角度。
    locations = {
        "J1": (usb_x, 26.5475, 0),
        "U2": (18, 14, 0),
        "U3": (2.25, 3.5, 90),
        "U1": (4, 19.5, 90),
        "SW1": (36, 4.5, 90),
        "SW2": (36, 13.5, 90),
        "TP2": (37, 19.5, 0),
        "TP1": (37, 22.5, 0),
        "TP3": (37, 25.5, 0),
        "D1": (6.5, 23.2, -90),
        "D2": (33, 22, 180),
        "C1": (2.5, 22.5, 180),
        "C2": (2.5, 16.5, 180),
        "C3": (5.5, 9, -90),
        "C4": (7, 9, -90),
        "C5": (30, 9.75, 180),
        "C6": (2.25, 1.5, 180),
        "R1": (5, 26, 180),
        "R2": (usb_x + 10, 26, 0),
        "R3": (30, 8, 0),
        "R4": (30, 11.5, 0),
        "R5": (6.5, 15, 0),
        "R6": (6.5, 16.65, 0),
        "R7": (4, 13.5, 90),
        "R8": (4, 10.5, -90),
        "R9": (29.5, 22, 0),
    }
    plan = json.loads(Path(__file__).with_name("climate.json").read_bytes())
    expected = {pin: net for net, pins in plan["nets"].items() for pin in pins}
    footprints = {fp.GetReference(): fp for fp in board.GetFootprints()}
    if footprints.keys() != locations.keys():
        raise ValueError("封装集合与温湿度板不符。")
    for ref, fp in footprints.items():
        for pad in fp.Pads():
            if not pad.GetNumber():
                continue
            key = f"{ref}.{pad.GetNumber()}"
            if key in plan["no_connect"] and pad.GetNetname().startswith("unconnected-("):
                continue
            if expected.get(key) != pad.GetNetname():
                raise ValueError(f"焊盘网络有误 {key}")
        x, y, angle = locations[ref]
        fp.SetOrientationDegrees(angle)
        fp.SetPosition(point(x, y))
        # 面积有限，顶层只印使用者操作所需的功能和极性，位号保留在装配图。
        fp.Reference().SetVisible(False)
    marks = [
        ("FABLOOM C3 v0.2", 32, 28.5),
        ("5V", usb_x - 8, 28.5),
        ("GND", usb_x + 7, 28.5),
        ("RESET", 36, 9),
        ("BOOT", 30, 14.5),
        ("TX", 34.5, 19),
        ("RX", 34.5, 23.7),
        ("GND", 33.75, 25.6),
        ("A", 31.7, 20.5),
        ("K", 34.3, 20.5),
        ("SHT", 2, 6),
    ]
    for text, x, y in marks:
        item = pcb.PCB_TEXT(board)
        item.SetText(text)
        lettering(item, x, y)
        board.Add(item)


def route(board: pcb.BOARD, usb_x: float) -> None:
    """以真实焊盘中心为锚点连接各模块并填充两面接地铜。

    Args:
        board: 已经布局且没有走线的电路板。
        usb_x: 接口中心的横坐标，单位为毫米。

    Raises:
        ValueError: 有异网连接、非 45 度斜线或越界过孔。
    """
    pads = {
        f"{fp.GetReference()}.{p.GetNumber()}": p for fp in board.GetFootprints() for p in fp.Pads()
    }

    def trace(name: str, *nodes: Point | str, width: float = 0.2, back: bool = False) -> None:
        """按顺序创建铜线段并拒绝跨网接入。

        Args:
            name: 实际 PCB 网名。
            *nodes: 位号与引脚号或板框相对毫米坐标。
            width: 线宽，单位为毫米。
            back: 选择底层铜，默认顶层。

        Raises:
            ValueError: 节点不属于指定网络或线段角度错误。
        """
        points = []
        for node in nodes:
            if isinstance(node, str):
                if pads[node].GetNetname() != name:
                    raise ValueError(f"{node} 与 {name} 不符")
                points.append(pads[node].GetPosition())
            else:
                points.append(point(*node))
        for start, end in zip(points, points[1:], strict=False):
            dx, dy = abs(end.x - start.x), abs(end.y - start.y)
            if min(dx, dy) > 1 and abs(dx - dy) > 1:
                raise ValueError(f"{name} 非正交或 45 度段 {start} {end}")
            if not dx and not dy:
                continue
            line = pcb.PCB_TRACK(board)
            line.SetLayer(pcb.B_Cu if back else pcb.F_Cu)
            line.SetNet(board.FindNet(name))
            line.SetWidth(pcb.FromMM(width))
            line.SetStart(start)
            line.SetEnd(end)
            board.Add(line)

    def via(name: str, at: Point) -> Point:
        """创建通孔并返回同一坐标供两层共用。

        Args:
            name: 过孔连接的网络。
            at: 板内毫米坐标。

        Returns:
            与过孔同心的走线端点。

        Raises:
            ValueError: 过孔超出板框。
        """
        if not (0 < at[0] < 40 and 0 < at[1] < 30):
            raise ValueError(f"过孔越界 {at}")
        item = pcb.PCB_VIA(board)
        item.SetPosition(point(*at))
        item.SetWidth(pcb.FromMM(0.6))
        item.SetDrill(pcb.FromMM(0.3))
        item.SetNet(board.FindNet(name))
        board.Add(item)
        return at

    # 连接器外壳焊脚之间预留 CC 线，两路分别下拉。VBUS 在进入 LDO 前经过保护管。
    x = usb_x
    trace("/CC1", "J1.A5", (x - 0.5, 24.55), (x - 1.3, 25.35), (6.475, 25.35), "R1.1")
    trace("/CC2", "J1.B5", (x + 0.5, 24.55), (x + 1.3, 25.35), (x + 8.525, 25.35), "R2.1")
    trace(
        "/VBUS",
        "J1.A9",
        (x + 1.52, 22.85),
        (x + 0.92, 22.25),
        (x - 1.52, 22.25),
        (7.25, 22.25),
        (7, 22.5),
        "D1.1",
        (4.95, 22.5),
        "C1.1",
        width=0.55,
    )
    trace("/VBUS", "J1.B9", (x - 1.52, 22.25), width=0.55)
    trace("/VBUS", "U1.1", (3.05, 22.275), "C1.1", width=0.55)
    trace("/VBUS", "U1.3", (4.95, 22.5), width=0.51)
    trace("+3V3", "U1.5", (3.05, 16.725), "C2.1", width=0.55)
    bottom = via("+3V3", (3.25, 15))
    top = via("+3V3", (3.5, 8))
    trace("+3V3", "C2.1", (3.275, 15.025), bottom, width=0.55)
    trace("+3V3", bottom, (3.5, 14.75), top, width=0.55, back=True)
    trace("+3V3", top, (3.725, 8.225), "C3.1", "C4.1", (9.025, 8.225), "U2.1", width=0.55)
    trace("+3V3", bottom, (3.925, 14.325), "R7.1", (4.675, 15), "R5.1", "R6.1")
    trace("+3V3", top, (4, 8.5), "R8.1")
    trace("+3V3", "U3.3", (2.65, 1.875), "C6.1", (3.5, 1.975), top)
    trace("/SCL", "U3.2", (2.65, 9.975), "R8.2", (4.325, 11), "U2.3")
    trace("/SDA", "U3.1", (1.85, 10.525), "R7.2", (4.175, 12.5), "U2.4")
    trace("/IO8", "R5.2", (7.325, 15.325), (9, 17), "U2.7")
    trace("/BOOT", "R6.2", (7.325, 17), (8.825, 18.5), "U2.8", (11.5, 18.5))
    trace("/BOOT", via("/BOOT", (11.5, 18.5)), (29.5, 18.5), via("/BOOT", (32.5, 15.5)), back=True)
    trace("/BOOT", (32.5, 15.5), (33.125, 15.5), (34.125, 16.5), (34.125, 10.5))
    # 将复位信号与启动信号分别沿屏蔽罩上下边穿过，避开中间接地焊盘。
    trace("/EN", "U2.2", via("/EN", (11.5, 9.5)))
    trace("/EN", (11.5, 9.5), via("/EN", (31.9, 9.5)), back=True)
    trace(
        "/EN",
        "R3.2",
        (30.825, 9.7),
        "C5.1",
        (31.65, 9.75),
        (31.9, 9.5),
        (34.125, 7.275),
        (34.125, 1.5),
    )
    trace("+3V3", "U2.1", via("+3V3", (11.5, 8)), width=0.51)
    trace("+3V3", (11.5, 8), via("+3V3", (28.15, 8)), back=True)
    trace("+3V3", (28.15, 8), "R3.1")
    trace("+3V3", (28.15, 8), (28.15, 10.475), "R4.1")
    trace("/IO2", "U2.16", (27.4, 11), (29.1, 12.7), (30.425, 12.7), (30.825, 12.3), "R4.2")
    trace("/TXD", "U2.12", (30.5, 17), (33, 19.5), "TP2.1")
    trace("/RXD", "U2.11", (30, 18.5), (31.5, 20), (34.5, 20), "TP1.1")
    trace("/STATUS", "U2.10", (26.75, 20.5), (28.25, 22), "R9.1")
    trace("/LED_A", "R9.2", "D2.2")
    for pin, at in [
        ("U1.2", (4, 19.45)),
        ("U2.9", (10.75, 20)),
        ("C1.2", (1, 23.225)),
        ("C2.2", (1, 15.775)),
        ("C3.2", (6.25, 9.775)),
        ("C5.2", (29.975, 10.5)),
        ("C6.2", (0.85, 2.125)),
        ("D1.2", (5.5, 23.9)),
        ("D2.1", (34.8, 22)),
        ("R1.2", (3.1, 26)),
        ("R2.2", (x + 11.9, 26)),
        ("TP3.1", (38.3, 25.5)),
    ]:
        trace("GND", pin, via("GND", at), width=0.32)
    trace("GND", "C3.2", "C4.2", width=0.32)
    trace("GND", "U3.4", (1.85, 1.875), "C6.2")
    for y in (1.5, 7.5, 10.5, 16.5):
        trace("GND", (37.875, y), via("GND", (39, y)), width=0.32)
    for side in (pcb.F_Cu, pcb.B_Cu):
        zone = pcb.ZONE(board)
        zone.SetLayer(side)
        zone.SetNet(board.FindNet("GND"))
        zone.SetLocalClearance(pcb.FromMM(0.22))
        zone.SetMinThickness(pcb.FromMM(0.2))
        zone.SetPadConnection(pcb.ZONE_CONNECTION_FULL)
        polygon = zone.Outline()
        polygon.NewOutline()
        # SHT4x 数据表 7.3 版第 5.3 节要求传感器下方仅保留引脚焊盘。
        # 从左侧板边进入的凹口同时移除两面地铜，避免中央铜区吸热。
        for at in (
            (0, 0),
            (4, 0),
            (4, 7),
            (32, 7),
            (32, 0),
            (40, 0),
            (40, 30),
            (0, 30),
            (0, 4.6),
            (3.25, 4.6),
            (3.25, 2.4),
            (0, 2.4),
        ):
            polygon.Append(point(*at))
        board.Add(zone)
    board.BuildConnectivity()
    pcb.ZONE_FILLER(board).Fill(board.Zones())


def main() -> None:
    """根据接口位置从未布局快照构建独立候选板。

    Raises:
        ValueError: 源板已布线、接口越界或输出已被占用。
        OSError: 原生保存失败。
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--usb-x", type=float, default=14)
    args = parser.parse_args()
    if args.output.exists() or not 14 <= args.usb_x <= 17 or args.output.suffix != ".kicad_pcb":
        raise ValueError("需要独立输出路径和 14 至 17 mm 的接口位置。")
    board = pcb.LoadBoard(str(args.source.resolve()))
    if board.GetTracks() or board.GetDrawings() or board.Zones():
        raise ValueError("请使用首次同步的空白板。")
    outline(board, 40, 30)
    place(board, args.usb_x)
    route(board, args.usb_x)
    if not pcb.SaveBoard(str(args.output.resolve()), board):
        raise OSError("保存板文件失败。")
    # pcbnew 首次保存时会生成完整规则，保留官方模组 0.20 mm 热孔和常规 0.30 mm 过孔。
    project = args.output.with_suffix(".kicad_pro")
    config = json.loads(project.read_bytes())
    rules = config["board"]["design_settings"]["rules"]
    rules["min_through_hole_diameter"] = 0.2
    project.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
