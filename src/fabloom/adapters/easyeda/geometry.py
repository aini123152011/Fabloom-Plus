"""将专业版铜层、走线和实填结果转换为毫米制板数据。"""

import json
import math
from collections import Counter

from shapely import build_area
from shapely.errors import GEOSException
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon

from ...core import MIL_TO_MM
from ...models import BoardData


def _number(value: object) -> float:
    """核对原生坐标或尺寸。

    Args:
        value: 原生数值。

    Returns:
        原单位的有限数。

    Raises:
        ValueError: 布尔值、非数值或非有限数。
    """
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError("原生几何缺少有效数值。")
    return value


def _point(x: object, y: object) -> list[float]:
    """沿用焊盘中心的原点和向上为正的纵轴。

    Args:
        x: 横坐标，单位 mil。
        y: 纵坐标，单位 mil。

    Returns:
        毫米制坐标。
    """
    return [_number(x) * MIL_TO_MM, _number(y) * MIL_TO_MM]


def _key(identifier: str, kind: str) -> str | int:
    """解析复合键中的关联编号。

    Args:
        identifier: 记录头内的 JSON 数组字符串。
        kind: 预期类型。

    Returns:
        父图元编号或层号。

    Raises:
        ValueError: 键格式或类型不匹配。
    """
    key = json.loads(identifier)
    if (
        not isinstance(key, list)
        or len(key) != 2
        or key[0] != kind
        or type(key[1]) not in (str, int)
    ):
        raise ValueError(f"{kind} 关联编号无效。")
    return key[1]


def _layer_id(value: object) -> int:
    """核对图元的层号，避免把布尔值当成顶层。

    Args:
        value: 原生层号。

    Returns:
        正整数层号。

    Raises:
        ValueError: 原生层号无效。
    """
    if type(value) is not int or value <= 0:
        raise ValueError("图元缺少有效的层号。")
    return value


def _layer_sets(records: dict[str, dict]) -> tuple[set[int], set[int]]:
    """按层定义区分启用的铜层和可排除的绘图层。

    Args:
        records: 当前板的有效记录，层号允许只保存在复合键里。

    Returns:
        启用的铜层编号和已知非铜层编号。

    Raises:
        ValueError: 层定义存在冲突或缺少有效铜层。
    """
    active: set[int] = set()
    non_copper = set(range(3, 15))
    outer = {1: "TOP", 2: "BOTTOM"}
    for key, row in records["PCB.LAYER"].items():
        if key.startswith("[") and json.loads(key)[:1] == ["LAYER_3D"]:
            continue
        encoded = _key(key, "LAYER") if key.startswith("[") else None
        number = _layer_id(row.get("layerId", encoded))
        kind = row["layerType"]
        if encoded is not None and number != encoded:
            raise ValueError("图层编号与记录键不一致。")
        if (number in outer or kind in outer.values()) and outer.get(number) != kind:
            raise ValueError("铜层编号与顶底层定义不一致。")
        if kind in ("TOP", "BOTTOM", "SIGNAL", "PLANE"):
            if type(row["use"]) is not bool:
                raise ValueError("缺少有效的铜层启用状态。")
            if row["use"]:
                active.add(number)
        else:
            non_copper.add(number)
    if not active or active & non_copper:
        raise ValueError("缺少可确定的铜层定义。")
    return active, non_copper


def _copper_layers(records: dict[str, dict], active: set[int]) -> dict[int, str]:
    """按物理叠层定位内层，从顶层向底层编号。

    Args:
        records: 当前 PCB 的原生记录。
        active: 已启用的铜层编号。

    Returns:
        编号到通用层名的映射，按物理层序排列。

    Raises:
        ValueError: 多层板缺少唯一的物理层序。
    """
    outer = {1: "F.Cu", 2: "B.Cu"}
    if not active - outer.keys():
        return {key: name for key, name in outer.items() if key in active}
    order = {
        _key(key, "LAYER_PHYS"): _number(row["zIndex"])
        for key, row in records["PCB.LAYER_PHYS"].items()
    }
    if (
        len(order) != len(records["PCB.LAYER_PHYS"])
        or not active <= order.keys()
        or len({order[key] for key in active}) != len(active)
    ):
        raise ValueError("多层板缺少唯一的物理层序。")
    layers = sorted(active, key=order.__getitem__)
    if layers[0] == 2:
        layers.reverse()
    if layers[0] != 1 or layers[-1] != 2:
        raise ValueError("物理层序与顶底层不一致。")
    return {key: outer.get(key, f"In{index}.Cu") for index, key in enumerate(layers)}


def _track(row: dict, layer: str, arc: bool) -> dict:
    """转换铜线，保留两点圆弧的弧中点供下游识别。

    Args:
        row: 原生线段或弧线记录。
        layer: 已确定的铜层名。
        arc: 是否为圆弧。

    Returns:
        与焊盘同坐标系的线段或圆弧。

    Raises:
        ValueError: 线段退化、线宽缺失或圆弧定义不受支持。
    """
    start = _point(row["startX"], row["startY"])
    end = _point(row["endX"], row["endY"])
    width = _number(row["width"]) * MIL_TO_MM
    if (
        not isinstance(row["netName"], str)
        or not row["netName"].strip()
        or width <= 0
        or math.dist(start, end) < 0.1 * MIL_TO_MM
    ):
        raise ValueError("铜线的网络、端点或线宽无效。")
    mid = []
    if arc:
        angle = _number(row["angle"])
        if row["arcType"] != "DOT" or not 0.01 <= abs(angle) <= 359.99:
            raise ValueError("圆弧定义无法确定弧中点。")
        # 逆时针为正，弓高为半弦长乘四分之一圆心角的正切。
        x, y = start
        dx, dy = end[0] - x, end[1] - y
        factor = math.tan(math.radians(angle) / 4)
        mid = [x + (dx + factor * dy) / 2, y + (dy - factor * dx) / 2]
    return {
        "net": row["netName"],
        "layer": [layer],
        "width": [width],
        "start": start,
        "end": end,
        "mid": mid,
    }


def _arc_points(start: list[float], end: list[float], angle: float) -> list[list[float]]:
    """以不超过 1 µm 的弦高误差展开有向圆弧，末点沿用原始坐标。

    Args:
        start: 弧起点，毫米。
        end: 弧终点，毫米。
        angle: 逆时针为正的扫角，度。

    Returns:
        不含起点的依序采样点。

    Raises:
        ValueError: 两端重合、扫角非法或所需分段数异常。
    """
    if start == end or not 1e-9 <= abs(angle) < 360:
        raise ValueError("铺铜圆弧缺少有效的弦或扫角。")
    sweep = math.radians(angle)
    x, y = start
    dx, dy = end[0] - x, end[1] - y
    offset = 0.5 / math.tan(sweep / 2)
    cx, cy = x + dx / 2 - dy * offset, y + dy / 2 + dx * offset
    radius = math.hypot(x - cx, y - cy)
    if not math.isfinite(radius) or radius <= 0:
        raise ValueError("铺铜圆弧半径无效。")
    # 弦高为 2r sin²(θ/4)，用半角式避免小角度相减损失精度。
    step = 4 * math.asin(math.sqrt(min(0.5, 0.001 / (2 * radius))))
    count = max(2, math.ceil(abs(sweep) / step))
    if count > 100_000:
        raise ValueError("铺铜圆弧分段数超过限制。")
    origin = math.atan2(y - cy, x - cx)
    points = []
    for index in range(1, count):
        theta = origin + sweep * index / count
        points.append([cx + radius * math.cos(theta), cy + radius * math.sin(theta)])
    return [*points, end]


def _path(path: list, unit: float = MIL_TO_MM) -> list[list[float]]:
    """解析矩形、连续直线和带有向扫角的圆弧。

    Args:
        path: 原生扁平坐标序列。
        unit: 每个坐标单位对应的毫米数，默认按 mil。

    Returns:
        保持原方向的毫米制顶点。

    Raises:
        ValueError: 缺少端点、指令未知或尺寸无效。
    """
    if not isinstance(path, list) or len(path) < 5:
        raise ValueError("缺少路径顶点。")
    if path[0] == "R" and len(path) == 7 and path[5:] == [0, 0]:
        x, y, width, height = (_number(v) * unit for v in path[1:5])
        if width <= 0 or height <= 0:
            raise ValueError("铺铜矩形尺寸无效。")
        return [[x, y], [x + width, y], [x + width, y - height], [x, y - height]]
    points = [[_number(v) * unit for v in path[:2]]]
    index = 2
    while index < len(path):
        command = path[index]
        if command == "ARC":
            if index + 3 >= len(path):
                raise ValueError("圆弧指令缺少扫角或终点。")
            end = [_number(v) * unit for v in path[index + 2 : index + 4]]
            points.extend(_arc_points(points[-1], end, _number(path[index + 1])))
            index += 4
        elif command == "L":
            index += 1
            if index == len(path) or isinstance(path[index], str):
                raise ValueError("直线指令缺少终点。")
            while index < len(path) and not isinstance(path[index], str):
                if index + 1 >= len(path):
                    raise ValueError("直线指令缺少终点。")
                points.append([_number(path[index]) * unit, _number(path[index + 1]) * unit])
                index += 2
        else:
            raise ValueError("未识别的铺铜路径指令。")
    return points


def _polygons(fill: dict, unit: float) -> list[Polygon]:
    """从一个实填单元恢复独立铜岛、嵌套孔洞与热焊盘连接线。

    Args:
        fill: POURED 中的一项填充结果。
        unit: 实填坐标与描边宽度的毫米换算系数。

    Returns:
        实填区域的各个多边形。

    Raises:
        ValueError: 边界损坏、相交或存在无法确认的描边。
    """
    width = _number(fill["strokeWidth"]) * unit
    paths = fill["path"]
    if not paths:
        raise ValueError("实填结果缺少路径。")
    if fill["fill"] is False and width > 0:
        strokes = []
        for path in paths:
            points = _path(path, unit)
            if len(points) != 2 or points[0] == points[1]:
                raise ValueError("仅支持非退化的直线热焊盘连接。")
            strokes.append(LineString(points).buffer(width / 2))
        return strokes
    if fill["fill"] is not True or width != 0:
        raise ValueError("实填结果含不支持的描边或网格铜。")
    rings = []
    for path in paths:
        points = _path(path, unit)
        if len(points) < 3:
            raise ValueError("实填轮廓顶点不足。")
        if math.dist(points[-1], points[0]) < 1e-9:
            points[-1] = points[0]
        elif "ARC" in path:
            raise ValueError("实填圆弧轮廓未闭合。")
        else:
            points.append(points[0])
        rings.append(points)
    boundaries = MultiLineString(rings)
    if not boundaries.is_simple or boundaries.is_empty:
        raise ValueError("实填轮廓为空或自相交。")
    area = build_area(boundaries)
    if area.is_empty or not area.is_valid or not isinstance(area, Polygon | MultiPolygon):
        raise ValueError("无法还原实填铜区域。")
    return [area] if isinstance(area, Polygon) else list(area.geoms)


def _zones(
    records: dict[str, dict], layers: dict[int, str], include_fills: bool
) -> tuple[list[dict], list[dict]]:
    """只从匹配父铺铜的实填记录构建参考面。

    Args:
        records: 当前板图元。
        layers: 物理铜层映射。
        include_fills: 是否输出逐点几何。

    Returns:
        铜区摘要及按需展开的毫米制实填铜。

    Raises:
        ValueError: 实填记录缺失或无法与铜区唯一匹配。
    """
    poured = records["PCB.POURED"]
    results = {_key(key, "POURED"): row["pourFill"] for key, row in poured.items()}
    if not results or len(results) != len(poured) or results.keys() != records["PCB.POUR"].keys():
        raise ValueError("缺少与铺铜轮廓一一对应的实填记录。")
    zones = []
    fills = []
    # 专业版 4.1 的 POURED 使用 10 mil，POUR 和走线仍使用 mil。
    version = str(records.get("PCB.DOCHEAD", {}).get("editVersion", ""))
    modern = version.startswith("4.1.")
    unit = 10 * MIL_TO_MM if modern else MIL_TO_MM
    for key, row in records["PCB.POUR"].items():
        layer = layers[_layer_id(row["layerId"])]
        net = row["netName"]
        if not isinstance(net, str) or not net.strip() or not results[key]:
            raise ValueError("铺铜缺少网络或填充结果。")
        outlines = [_path(path) for path in row["path"]]
        if not outlines or any(len(path) < 3 for path in outlines):
            raise ValueError("铺铜边界缺少有效顶点。")
        zones.append({"net": net, "layers": [layer], "filled": True, "outlines": outlines})
        # 专业版在实填外圈和每个内孔沿中心线再描一次边，线宽取铺铜精度（mil）。
        edge = 0.0
        if modern:
            settings = row["pourType"]
            edge = _number(settings["fineness"]) * MIL_TO_MM / 2
            if settings["pourType"] != "SOLID" or edge <= 0:
                raise ValueError("缺少有效的实心铺铜精度。")
        for fill in results[key]:
            # 机械契约也使用填充状态，摘要模式仍需核实每个填充单元。
            if bool(fill.get("id")) != modern:
                raise ValueError("无法确认该版本实填单元的坐标单位。")
            polygons = _polygons(fill, unit)
            if include_fills:
                for polygon in polygons:
                    if edge and fill["fill"]:
                        polygon = polygon.buffer(edge)
                    fills.append(
                        {
                            "net": net,
                            "layer": layer,
                            "points": list(polygon.exterior.coords),
                            "holes": [list(hole.coords) for hole in polygon.interiors],
                        }
                    )
    return zones, fills


def read_copper(records: dict[str, dict], board: BoardData, include_fills: bool) -> None:
    """分别发布完整的走线和铜区，缺件时保留该类原生图元供快照比较。

    Args:
        records: 同一块 PCB 的最终有效原生记录。
        board: 已包含焊盘与器件的回读，原地补充几何。
        include_fills: 是否展开实填铜顶点。
    """
    issues: dict[str, str] = {}
    board["geometry_issues"] = issues
    via_nets = [via.get("netName") for via in records["PCB.VIA"].values()]
    counts = Counter(net for net in via_nets if isinstance(net, str) and net.strip())
    board["via_count"] = dict(counts)
    if counts.total() != len(via_nets):
        issues["via_nets"] = "过孔缺少有效网络。"
    try:
        active, non_copper = _layer_sets(records)
        board["copper_layers"] = sorted(active)
        layers = _copper_layers(records, active)
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        issues["layers"] = f"无法确认铜层与叠层顺序，{exc}"
        return
    board["copper_layers"] = list(layers.values())
    try:
        tracks = []
        for tag in ("LINE", "ARC", "POLY", "UNKNOWN_TRACE"):
            for row in records[f"PCB.{tag}"].values():
                number = _layer_id(row["layerId"])
                if number in non_copper:
                    continue
                if tag not in ("LINE", "ARC"):
                    raise ValueError("未支持的铜层路径需要在原生编辑器复核。")
                tracks.append(_track(row, layers[number], tag == "ARC"))
        if "via_nets" in issues:
            raise ValueError(issues["via_nets"])
        vias = [
            {"net": v["netName"], "at": _point(v["centerX"], v["centerY"])}
            for v in records["PCB.VIA"].values()
        ]
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        issues["tracks_mm"] = f"无法完整量测走线和过孔，{exc}"
    else:
        board["tracks"] = tracks
        board["vias"] = vias
        board["capabilities"]["tracks_mm"] = True
    try:
        zones, fills = _zones(records, layers, include_fills)
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError, GEOSException) as exc:
        issues["filled_copper"] = f"无法确认实填铜，{exc}"
        return
    board["zones"] = zones
    board["capabilities"]["filled_copper"] = True
    if include_fills:
        board["filled_copper"] = fills
