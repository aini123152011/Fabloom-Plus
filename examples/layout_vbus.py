"""用 KiCad 10 自带的 Python 布局已同步的 VBUS 验证板。"""

import argparse
import math
from pathlib import Path

import pcbnew as pcb


def point(x: float, y: float) -> pcb.VECTOR2I:
    """将相对板框左上角的毫米坐标换算成 KiCad 内部坐标。

    Args:
        x: 向右的距离，单位为毫米。
        y: 向下的距离，单位为毫米。

    Returns:
        以纳米为单位的绝对坐标向量。
    """
    return pcb.VECTOR2I(round((100 + x) * 1_000_000), round((70 + y) * 1_000_000))


def outline(board: pcb.BOARD, width: float = 24, height: float = 14) -> None:
    """添加四条直边和四个相切圆角。

    Args:
        board: 需要设置圆角矩形板框的空白板。
        width: 板宽，默认 24 毫米。
        height: 板高，默认 14 毫米。
    """
    radius = 1.5
    offset = radius - radius / math.sqrt(2)
    corners = [
        ((0, radius), (offset, offset), (radius, 0)),
        ((width - radius, 0), (width - offset, offset), (width, radius)),
        ((width, height - radius), (width - offset, height - offset), (width - radius, height)),
        ((radius, height), (offset, height - offset), (0, height - radius)),
    ]
    for index, (start, middle, end) in enumerate(corners):
        arc = pcb.PCB_SHAPE(board)
        arc.SetShape(pcb.SHAPE_T_ARC)
        arc.SetArcGeometry(point(*start), point(*middle), point(*end))
        edge = pcb.PCB_SHAPE(board)
        edge.SetShape(pcb.SHAPE_T_SEGMENT)
        edge.SetStart(point(*corners[index - 1][2]))
        edge.SetEnd(point(*start))
        for item in (arc, edge):
            item.SetLayer(pcb.Edge_Cuts)
            item.SetWidth(pcb.FromMM(0.05))
            board.Add(item)


def lettering(item: pcb.PCB_TEXT, x: float, y: float) -> None:
    """设置水平丝印的统一字高、线宽和中心位置。

    Args:
        item: 原生位号字段或板面文字。
        x: 相对板框左边的毫米距离。
        y: 相对板框上边的毫米距离。
    """
    item.SetLayer(pcb.F_SilkS)
    item.SetPosition(point(x, y))
    item.SetTextAngleDegrees(0)
    item.SetTextSize(pcb.VECTOR2I(pcb.FromMM(0.85), pcb.FromMM(0.85)))
    item.SetTextThickness(pcb.FromMM(0.14))


def populate(board: pcb.BOARD) -> None:
    """先定位三个接口，再对齐电阻和滤波电容并标注极性。

    Args:
        board: 已按示例原理图执行封装同步的板。

    Raises:
        ValueError: 封装、焊盘网络或初始位置与示例不匹配。
    """
    # 每行依次为器件中心、逆时针角度、位号中心和按焊盘序号排列的网名。
    places = {
        "TP1": (2.5, 5, 0, 2.5, 3.1, ["/VBUS"]),
        "TP2": (21.5, 5, 0, 21.5, 3.1, ["/VBUS_ADC"]),
        "TP3": (2.5, 10.5, 0, 2.5, 8.7, ["GND"]),
        "R1": (8, 5, 0, 8, 3.5, ["/VBUS", "/VBUS_ADC"]),
        "R2": (12, 8.5, -90, 13.8, 8.5, ["/VBUS_ADC", "GND"]),
        "C1": (16, 8.5, -90, 17.8, 8.5, ["/VBUS_ADC", "GND"]),
    }
    footprint_map = {fp.GetReference(): fp for fp in board.GetFootprints()}
    if footprint_map.keys() != places.keys():
        raise ValueError("验证板仅适用于 vbus-monitor 计划中的六个封装。")
    for ref, (x, y, angle, label_x, label_y, nets) in places.items():
        fp = footprint_map[ref]
        if fp.GetPosition() != pcb.VECTOR2I(0, 0):
            raise ValueError(f"{ref} 已经定位，需使用初次同步的板文件。")
        if {p.GetNumber(): p.GetNetname() for p in fp.Pads()} != dict(
            zip([str(i + 1) for i in range(len(nets))], nets, strict=True)
        ):
            raise ValueError(f"{ref} 焊盘与示例网表不匹配。")
        fp.SetOrientationDegrees(angle)
        fp.SetPosition(point(x, y))
        lettering(fp.Reference(), label_x, label_y)
    for text, x, y in (
        ("FABLOOM   /   VBUS   v0.1", 12, 1.45),
        ("+5V", 2.5, 6.9),
        ("ADC", 21.5, 6.9),
        ("GND", 2.5, 12.4),
        ("2:1    /    318 Hz", 12, 12.4),
    ):
        item = pcb.PCB_TEXT(board)
        item.SetText(text)
        lettering(item, x, y)
        board.Add(item)


def route(board: pcb.BOARD) -> None:
    """按实际焊盘中心布线并用三个接地过孔连接底层整面铜。

    Args:
        board: 已完成封装布局的验证板。
    """
    pads = {
        f"{fp.GetReference()}.{p.GetNumber()}": p.GetPosition()
        for fp in board.GetFootprints()
        for p in fp.Pads()
    }
    runs = [
        ("/VBUS", 0.51, [pads["TP1.1"], pads["R1.1"]]),
        ("/VBUS_ADC", 0.2, [pads["R1.2"], point(12, 5), point(16, 5), pads["TP2.1"]]),
        ("/VBUS_ADC", 0.2, [point(12, 5), pads["R2.1"]]),
        ("/VBUS_ADC", 0.2, [point(16, 5), pads["C1.1"]]),
        ("GND", 0.51, [pads["TP3.1"], point(4.5, 10.5)]),
        ("GND", 0.51, [pads["R2.2"], point(12, 10.5)]),
        ("GND", 0.51, [pads["C1.2"], point(16, 10.5)]),
    ]
    for name, width, points in runs:
        for start, end in zip(points, points[1:], strict=False):
            track = pcb.PCB_TRACK(board)
            track.SetLayer(pcb.F_Cu)
            track.SetStart(start)
            track.SetEnd(end)
            track.SetWidth(pcb.FromMM(width))
            track.SetNet(board.FindNet(name))
            board.Add(track)
    for x in (4.5, 12, 16):
        via = pcb.PCB_VIA(board)
        via.SetPosition(point(x, 10.5))
        via.SetWidth(pcb.FromMM(0.65))
        via.SetDrill(pcb.FromMM(0.3))
        via.SetNet(board.FindNet("GND"))
        board.Add(via)
    plane = pcb.ZONE(board)
    plane.SetLayer(pcb.B_Cu)
    plane.SetNet(board.FindNet("GND"))
    plane.SetLocalClearance(pcb.FromMM(0.25))
    plane.SetMinThickness(pcb.FromMM(0.25))
    plane.SetPadConnection(pcb.ZONE_CONNECTION_FULL)
    polygon = plane.Outline()
    polygon.NewOutline()
    for x, y in ((0, 0), (24, 0), (24, 14), (0, 14)):
        polygon.Append(point(x, y))
    board.Add(plane)
    board.BuildConnectivity()
    pcb.ZONE_FILLER(board).Fill(board.Zones())


def main() -> None:
    """读取初次同步的板文件并将完成的布局保存至独立路径。

    Raises:
        ValueError: 输入已有布局、文件名不符或输出路径已存在。
        OSError: KiCad 无法保存板文件。
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="初次同步的 PCB 路径")
    parser.add_argument("output", type=Path, help="新布局的独立输出路径")
    args = parser.parse_args()
    if (
        args.output.exists()
        or args.source.suffix != ".kicad_pcb"
        or args.output.suffix != ".kicad_pcb"
    ):
        raise ValueError("需要输入原生板文件和一个未使用的 .kicad_pcb 输出路径。")
    board = pcb.LoadBoard(str(args.source.resolve()))
    if board.GetTracks() or board.GetDrawings() or board.Zones():
        raise ValueError("源文件已有板图，请使用首次同步的副本。")
    outline(board)
    populate(board)
    route(board)
    if not pcb.SaveBoard(str(args.output.resolve()), board):
        raise OSError("保存布局失败。")


if __name__ == "__main__":
    main()
