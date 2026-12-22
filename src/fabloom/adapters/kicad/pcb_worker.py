"""由 KiCad 自带解释器执行的候选板编辑器，标准输入只接收已验证的计划。"""

import json
import math
import sys

import pcbnew as pcb


def xy(point):
    """提取整数坐标，保留 KiCad 的纳米精度。

    Args:
        point: 原生二维坐标。

    Returns:
        可作字典键的纳米坐标对。
    """
    return point.x, point.y


def outline(board, point, width, height, radius):
    """构造四段直线和四段相切圆弧组成的板框。

    Args:
        board: 已同步的空板。
        point: 毫米坐标转换函数。
        width: 板宽，单位为毫米。
        height: 板高，单位为毫米。
        radius: 圆角半径，单位为毫米。
    """
    offset = radius * (1 - 1 / math.sqrt(2))
    corners = [
        ((0, radius), (offset, offset), (radius, 0)),
        ((width - radius, 0), (width - offset, offset), (width, radius)),
        ((width, height - radius), (width - offset, height - offset), (width - radius, height)),
        ((radius, height), (offset, height - offset), (0, height - radius)),
    ]
    for index, (start, middle, end) in enumerate(corners):
        arc = pcb.PCB_SHAPE(board)
        arc.SetShape(pcb.SHAPE_T_ARC)
        arc.SetArcGeometry(point(start), point(middle), point(end))
        edge = pcb.PCB_SHAPE(board)
        edge.SetShape(pcb.SHAPE_T_SEGMENT)
        edge.SetStart(point(corners[index - 1][2]))
        edge.SetEnd(point(start))
        for item in (arc, edge):
            item.SetLayer(pcb.Edge_Cuts)
            item.SetWidth(pcb.FromMM(0.05))
            board.Add(item)


def lettering(text, at):
    """统一顶层文字的位置和笔画。

    Args:
        text: 原生位号或文字对象。
        at: 文字中心的原生坐标。
    """
    text.SetVisible(True)
    text.SetLayer(pcb.F_SilkS)
    text.SetPosition(at)
    text.SetTextAngleDegrees(0)
    text.SetTextSize(pcb.VECTOR2I(850000, 850000))
    text.SetTextThickness(140000)


def route_candidates(start, end, reverse):
    """按路径长度优先枚举直连、单折和两端平行引出的斜折路径。

    Args:
        start: 原生起点，单位为纳米。
        end: 原生终点，单位为纳米。
        reverse: 交换等长候选的优先顺序。

    Yields:
        不含零长度段的连续路径。斜折绕行步长为 0.25 毫米。
    """
    dx, dy = end.x - start.x, end.y - start.y
    if not dx or not dy or abs(dx) == abs(dy):
        yield [start, end]
    else:
        length = min(abs(dx), abs(dy))
        step = pcb.VECTOR2I(length if dx > 0 else -length, length if dy > 0 else -length)
        bends = [start + step, end - step]
        for point in reversed(bends) if reverse else bends:
            yield [start, point, end]
    # 沿主轴前进，侧移段与直线成 45 度，两个侧移段之间须留出直线。
    vertical = abs(dy) > abs(dx)
    major, minor = (dy, dx) if vertical else (dx, dy)
    sign = 1 if major > 0 else -1
    for offset in range(250000, (abs(major) - abs(minor) + 1) // 2, 250000):
        for side in (-1, 1) if reverse else (1, -1):
            shift = max(0, minor) + offset if side > 0 else min(0, minor) - offset
            lead = sign * abs(shift)
            tail = major - sign * abs(shift - minor)
            a, b = (shift, lead) if vertical else (lead, shift)
            c, d = (shift, tail) if vertical else (tail, shift)
            yield [start, start + pcb.VECTOR2I(a, b), start + pcb.VECTOR2I(c, d), end]


def route_clear(board, net, layer, width, path, clearance):
    """用 KiCad 实际铜形状检查候选路径的边界和异网间距。

    Args:
        board: 含器件、过孔和已完成走线的原生板。
        net: 当前网络对象。
        layer: 原生铜层编号。
        width: 线宽，单位为纳米。
        path: 候选折点列表。
        clearance: 要求的异网铜净距，单位为纳米。

    Returns:
        所有折点在边界内，且各段均满足间距时返回真。圆角和禁布区由 DRC 复检。
    """
    bounds = board.GetBoardEdgesBoundingBox().GetInflated(-(clearance + width // 2))
    if not all(bounds.Contains(point) for point in path):
        return False
    segments = [pcb.SHAPE_SEGMENT(a, b, width) for a, b in zip(path, path[1:], strict=False)]
    for item in [*board.GetPads(), *board.GetTracks()]:
        if item.GetNetCode() == net.GetNetCode() or not item.IsOnLayer(layer):
            continue
        shape = item.GetEffectiveShape(layer)
        if any(shape.Collide(segment, clearance) for segment in segments):
            return False
    return True


def silk_via_conflicts(board):
    """复查顶层位号和自由文字包围框与盖油过孔的交叠。

    Args:
        board: 保存后重载的原生板。

    Returns:
        文字、过孔网名及绝对毫米坐标，供图面复核定位。
    """
    labels = [fp.Reference() for fp in board.GetFootprints() if fp.Reference().IsVisible()]
    labels.extend(item for item in board.GetDrawings() if isinstance(item, pcb.PCB_TEXT))
    vias = [t for t in board.GetTracks() if isinstance(t, pcb.PCB_VIA) and t.IsOnLayer(pcb.F_Cu)]
    conflicts = []
    for text in labels:
        if text.GetLayer() != pcb.F_SilkS:
            continue
        box = text.GetBoundingBox()
        for via in vias:
            x, y = xy(via.GetPosition())
            dx = max(box.GetLeft() - x, x - box.GetRight(), 0)
            dy = max(box.GetTop() - y, y - box.GetBottom(), 0)
            if math.hypot(dx, dy) <= via.GetFrontWidth() / 2:
                conflicts.append(
                    {"text": text.GetText(), "net": via.GetNetname(), "at_mm": [x / 1e6, y / 1e6]}
                )
    return conflicts


def connect(board, net, layer, width, start, end, reverse, clearance_mm=None):
    """选择水平、垂直或 45 度直连，必要时插入一个过渡点。

    Args:
        board: 原生候选板。
        net: 已存在的网络对象。
        layer: 原生层号。
        width: 线宽，单位为纳米。
        start: 起点。
        end: 终点。
        reverse: 复检遇到冲突后尝试从另一端引出斜线。
        clearance_mm: 可选异网净距，单位为毫米，省略时沿用原来的直连策略。

    Returns:
        本次自动加入的转折数量。

    Raises:
        ValueError: 无候选路径满足给定的异网铜净距。
    """
    dx, dy = end.x - start.x, end.y - start.y
    if not dx and not dy:
        return 0
    for path in route_candidates(start, end, reverse):
        if clearance_mm is None or route_clear(
            board, net, layer, width, path, pcb.FromMM(clearance_mm)
        ):
            break
    else:
        raise ValueError(f"{net.GetNetname()} 无可行路径，请调整控制点或器件位置。")
    for a, b in zip(path, path[1:], strict=False):
        trace = pcb.PCB_TRACK(board)
        trace.SetNet(net)
        trace.SetLayer(layer)
        trace.SetWidth(width)
        trace.SetStart(a)
        trace.SetEnd(b)
        board.Add(trace)
    return len(path) - 2


def edit(path, plan):
    """执行一轮布局、端点重连、铺铜和保存后回读。

    Args:
        path: 独立候选板路径。
        plan: 已解析父子关系的布局计划。

    Returns:
        转折数、受影响的线段数和重载校验的位号。

    Raises:
        ValueError: 锁定对象、未知网络、歧义端点或回读不一致。
        OSError: 原生保存失败。
    """
    board = pcb.LoadBoard(path)
    if board.GetCopperLayerCount() not in (2, 4):
        raise ValueError("当前布局入口支持双层板或四层板。")
    if plan["create"]:
        if board.GetDrawings() or board.GetTracks() or board.Zones():
            raise ValueError("新板已有图形、走线或铜区。")
        if plan["inner_planes"]:
            board.SetCopperLayerCount(4)
        elif board.GetCopperLayerCount() != 2:
            raise ValueError("初次布局四层板需声明两个内层网络。")
    origin = tuple(round(value * 1e6) for value in plan["origin"])

    def point(at):
        """换算相对板框的坐标。

        Args:
            at: 右下为正的毫米坐标对。

        Returns:
            原生绝对坐标。
        """
        return pcb.VECTOR2I(origin[0] + round(at[0] * 1e6), origin[1] + round(at[1] * 1e6))

    def network(name):
        """按原生名称定位网络。

        Args:
            name: 原生网名。

        Returns:
            已确认的原生网络。

        Raises:
            ValueError: 板上没有指定网络。
        """
        result = board.FindNet(name)
        if not result or not result.GetNetCode():
            raise ValueError(f"未知网络 {name}")
        return result

    width, height = plan["width"], plan["height"]
    if plan["create"]:
        outline(board, point, width, height, plan["radius_mm"])
    parts = {fp.GetReference(): fp for fp in board.GetFootprints()}
    moved: dict[tuple[int, tuple], pcb.VECTOR2I] = {}
    for ref, at in plan["positions"].items():
        fp = parts[ref]
        if fp.IsLocked() or fp.GetLayer() != pcb.F_Cu:
            raise ValueError(f"{ref} 锁定或位于底面。")
        old = [(pad, xy(pad.GetPosition())) for pad in fp.Pads()]
        spec = plan["place"][ref]
        if spec["angle"] is not None:
            fp.SetOrientationDegrees(spec["angle"])
        fp.SetPosition(point(at))
        if spec["label"] is not None:
            lettering(
                fp.Reference(), point([a + b for a, b in zip(at, spec["label"], strict=True)])
            )
        elif plan["create"]:
            fp.Reference().SetVisible(False)
        if not plan["create"]:
            for pad, prior in old:
                key = (pad.GetNetCode(), prior)
                if key in moved and xy(moved[key]) != xy(pad.GetPosition()):
                    raise ValueError(f"{ref} 存在重叠端点，需分开规划。")
                moved[key] = pad.GetPosition()
    for mark in plan["marks"]:
        item = pcb.PCB_TEXT(board)
        item.SetText(mark["text"])
        lettering(item, point(mark["at"]))
        board.Add(item)
    bends = changed = 0
    for trace in list(board.GetTracks()):
        # 过孔和底层走线保留原位。只有落在顶层焊盘中心的端点跟随器件。
        if isinstance(trace, pcb.PCB_VIA) or trace.GetLayer() != pcb.F_Cu:
            continue
        a, b = trace.GetStart(), trace.GetEnd()
        start = moved.get((trace.GetNetCode(), xy(a)), a)
        end = moved.get((trace.GetNetCode(), xy(b)), b)
        if xy(start) == xy(a) and xy(end) == xy(b):
            continue
        if trace.IsLocked() or isinstance(trace, pcb.PCB_ARC):
            raise ValueError("移动将改变已锁定的线段或圆弧。")
        bends += connect(
            board, trace.GetNet(), trace.GetLayer(), trace.GetWidth(), start, end, plan["reverse"]
        )
        board.Remove(trace)
        changed += 1
    pads: dict[str, list] = {}
    for ref, fp in parts.items():
        for pad in fp.Pads():
            pads.setdefault(ref + "." + pad.GetNumber(), []).append(pad)
    # 先放置计划中的过孔，确保避障包含本轮新增的垂直连接。
    for name, locations in plan["vias"].items():
        for at in locations:
            via = pcb.PCB_VIA(board)
            via.SetPosition(point(at))
            via.SetWidth(650000)
            via.SetDrill(300000)
            via.SetNet(network(name))
            board.Add(via)
    for trace in plan["traces"]:
        points = []
        net = network(trace["net"])
        layer = pcb.F_Cu if trace["side"] == "front" else pcb.B_Cu
        for node in trace["nodes"]:
            if isinstance(node, str):
                found = pads[node]
                if (
                    len(found) != 1
                    or found[0].GetNetCode() != net.GetNetCode()
                    or not found[0].IsOnLayer(layer)
                ):
                    raise ValueError(f"{node} 焊盘不唯一、网络不符或所在层错误。")
                points.append(found[0].GetPosition())
            else:
                points.append(point(node))
        for a, b in zip(points, points[1:], strict=False):
            bends += connect(
                board,
                net,
                layer,
                pcb.FromMM(trace["width_mm"]),
                a,
                b,
                plan["reverse"],
                trace.get("clearance_mm"),
            )
    rectangle = ((0, 0), (width, 0), (width, height), (0, height))
    planes = []
    if plan["inner_planes"]:
        reference, supply = plan["inner_planes"]
        planes.append((pcb.In1_Cu, reference, rectangle, 0))
        planes.append((pcb.In2_Cu, supply, rectangle, 0))
        # 附加分区优先填充，主电源区由 KiCad 按净距自动退让。
        for name, points in plan.get("power_partitions", {}).items():
            planes.append((pcb.In2_Cu, name, points, 1))
    if plan["plane"]:
        planes.append((pcb.B_Cu, plan["plane"], rectangle, 0))
    if plan.get("front_plane"):
        planes.append((pcb.F_Cu, plan["front_plane"], rectangle, 0))
    for layer, name, boundary, priority in planes:
        plane = pcb.ZONE(board)
        plane.SetNet(network(name))
        plane.SetLayer(layer)
        plane.SetAssignedPriority(priority)
        plane.SetLocalClearance(250000)
        plane.SetMinThickness(250000)
        if plan.get("thermal_relief") and layer in (pcb.F_Cu, pcb.B_Cu):
            plane.SetPadConnection(pcb.ZONE_CONNECTION_THERMAL)
            plane.SetThermalReliefGap(pcb.FromMM(0.25))
            plane.SetThermalReliefSpokeWidth(pcb.FromMM(0.32))
        else:
            plane.SetPadConnection(pcb.ZONE_CONNECTION_FULL)
        shape = plane.Outline()
        shape.NewOutline()
        for at in boundary:
            shape.Append(point(at))
        board.Add(plane)
    board.BuildConnectivity()
    if board.Zones():
        pcb.ZONE_FILLER(board).Fill(board.Zones())
    # 首次保存默认会把 PCB 编辑器的默认选项写入工程设置，改版范围仅限板文件。
    if not pcb.SaveBoard(path, board, aSkipSettings=True):
        raise OSError("KiCad 未能保存板文件。")
    loaded = pcb.LoadBoard(path)
    if loaded.GetCopperLayerCount() != board.GetCopperLayerCount():
        raise ValueError("保存后铜层数量发生变化。")
    for layer, name, _, priority in planes:
        if not any(
            z.GetLayer() == layer
            and z.GetNetname() == name
            and z.GetAssignedPriority() == priority
            and z.HasFilledPolysForLayer(layer)
            for z in loaded.Zones()
        ):
            raise ValueError(f"保存后覆铜未生效 {name}。")
    saved = {fp.GetReference(): xy(fp.GetPosition()) for fp in loaded.GetFootprints()}
    for ref, at in plan["positions"].items():
        if saved.get(ref) != xy(point(at)):
            raise ValueError(f"{ref} 保存后定位变化。")
    return {
        "bends": bends,
        "reconnected": changed,
        "placed": sorted(plan["positions"]),
        "silk_via_conflicts": silk_via_conflicts(loaded),
    }


if __name__ == "__main__":
    print(json.dumps(edit(sys.argv[1], json.load(sys.stdin))))
