"""从 KiCad XML、板文件和原生检查报告提取可复核的设计事实。"""

import json
import math
import tempfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

import sexpdata

from ...core import digest
from ...models import BoardData, SchematicData
from . import run


def schematic_data(path: Path) -> SchematicData:
    """启动 KiCad 重新加载图纸并导出实际连接。

    Args:
        path: 顶层原理图路径。

    Returns:
        位号到器件属性、网名到有序引脚列表的映射及源文件摘要。

    Raises:
        ValueError: 导出缺少器件或网表节点，或存在重复位号。
    """
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "netlist.xml"
        run("sch", "export", "netlist", "--format", "kicadxml", "-o", dest, path)
        tree = ET.parse(dest)
    if tree.find("components") is None or tree.find("nets") is None:
        raise ValueError("KiCad 导出网表缺少器件或网络节点。")
    components: dict[str, dict] = {}
    for item in tree.findall("components/comp"):
        ref = item.attrib["ref"]
        if ref in components:
            raise ValueError(f"网表中有重复位号 {ref}")
        lib = item.find("libsource")
        components[ref] = {
            "value": item.findtext("value", ""),
            "footprint": item.findtext("footprint", ""),
            "symbol": f"{lib.get('lib')}:{lib.get('part')}" if lib is not None else "",
        }
        for field in item.findall("fields/field"):
            key = field.get("name", "").lower()
            if key in {"mpn", "lcsc", "manufacturer"} and field.text:
                components[ref][key] = field.text.strip()
    nets = {
        net.attrib["name"]: sorted(
            f"{p.attrib['ref']}.{p.attrib['pin']}" for p in net.findall("node")
        )
        for net in tree.findall("nets/net")
    }
    functions = {
        f"{node.attrib['ref']}.{node.attrib['pin']}": node.attrib["pinfunction"]
        for node in tree.findall("nets/net/node")
        if node.get("pinfunction")
    }
    return {"sha256": digest(path), "components": components, "nets": nets, "functions": functions}


def children(node: list, key: str) -> list[list]:
    """筛选 S 表达式中的直接子节点。

    Args:
        node: 一个已解析的表达式。
        key: 需要匹配的节点名称。

    Returns:
        按文件顺序排列的同名节点，排除其他层级的同名属性。
    """
    return [row for row in node[1:] if isinstance(row, list) and row and str(row[0]) == key]


def fields(node: list, key: str) -> list:
    """读取第一个匹配属性的参数。

    Args:
        node: 已解析的父节点。
        key: 属性名称。

    Returns:
        属性值列表，缺失时返回空列表。
    """
    matches = children(node, key)
    return matches[0][1:] if matches else []


def rectangular_bounds(edges: list[list]) -> tuple[float, float, float, float] | None:
    """从矩形或圆角矩形的板框中心线提取外接范围。

    Args:
        edges: 板级 Edge.Cuts 图元，坐标单位为毫米。

    Returns:
        左、上、右、下四个坐标。轮廓不闭合或形状无法确认时返回空值。
    """
    segments = [(fields(edge, "start"), fields(edge, "end")) for edge in edges]
    if not segments or any(len(point) != 2 for pair in segments for point in pair):
        return None
    points = [tuple(point) for pair in segments for point in pair]
    left, right = min(x for x, _ in points), max(x for x, _ in points)
    top, bottom = min(y for _, y in points), max(y for _, y in points)
    if left == right or top == bottom:
        return None
    if len(edges) == 1 and str(edges[0][0]) == "gr_rect":
        return left, top, right, bottom

    # 每个端点都应恰好连接两个图元，四条直边分别位于外接框的四侧。
    if set(Counter(points).values()) != {2}:
        return None
    sides = []
    for edge, (start, end) in zip(edges, segments, strict=True):
        x1, y1 = start
        x2, y2 = end
        if str(edge[0]) == "gr_line" and start != end:
            if x1 == x2 and x1 in (left, right):
                sides.append(("x", x1))
            elif y1 == y2 and y1 in (top, bottom):
                sides.append(("y", y1))
            else:
                return None
        elif str(edge[0]) == "gr_arc":
            # 圆角的两端分别与横边、竖边相切。用弧中点排除反向、长弧或外凸圆弧。
            if x2 in (left, right):
                x1, y1, x2, y2 = x2, y2, x1, y1
            if x1 not in (left, right) or y2 not in (top, bottom):
                return None
            middle = fields(edge, "mid")
            expected = (x2 + (x1 - x2) / math.sqrt(2), y1 + (y2 - y1) / math.sqrt(2))
            if (
                len(middle) != 2
                or not math.isclose(abs(x1 - x2), abs(y1 - y2), abs_tol=1e-5)
                or math.dist(middle, expected) > 1e-5
            ):
                return None
        else:
            return None
    if len(sides) != 4 or len(set(sides)) != 4:
        return None
    return left, top, right, bottom


def pad_center(at: list, pad: list) -> list[float]:
    """把封装局部焊盘中心转换成板文件中的绝对毫米坐标。

    Args:
        at: 封装原点和可选逆时针角度。
        pad: KiCad 原生焊盘节点。

    Returns:
        从板文件原点向右、向下的距离，精确到纳米。
    """
    dx, dy = fields(pad, "at")[:2]
    angle = math.radians(at[2] if len(at) == 3 else 0)
    # KiCad 板坐标的纵轴向下，封装逆时针旋转时局部横轴向上偏转。
    return [
        round(at[0] + dx * math.cos(angle) + dy * math.sin(angle), 6),
        round(at[1] - dx * math.sin(angle) + dy * math.cos(angle), 6),
    ]


def _mechanical_data(
    root: list, footprints: list[list]
) -> tuple[dict | None, tuple[float, float] | None]:
    """读取板框尺寸和圆形钻孔，按机械契约的左上角原点对齐。

    Args:
        root: 已解析的 KiCad 板文件根节点。
        footprints: 板上全部封装，包含机械孔和封装内板框图元。

    Returns:
        毫米制板框、圆孔和左上角原点。缺少板框或轮廓复杂时原点为空。
    """
    edges = [
        item
        for item in root[1:]
        if isinstance(item, list) and item and fields(item, "layer") == ["Edge.Cuts"]
    ]
    if any(
        fields(item, "layer") == ["Edge.Cuts"]
        for fp in footprints
        for item in fp[2:]
        if isinstance(item, list) and item
    ):
        return {"manual_review": "板框包含封装内图元，请在 KiCad 中复核外形和孔位。"}, None
    if not edges:
        return None, None
    bounds = rectangular_bounds(edges)
    if bounds is None:
        return {"manual_review": "请复核板框闭合情况及非标准矩形的外形和孔位。"}, None
    left, top, right, bottom = bounds
    holes = []
    for fp in footprints:
        at = fields(fp, "at")
        for pad in children(fp, "pad"):
            drill = fields(pad, "drill")
            if str(pad[2]) not in ("np_thru_hole", "thru_hole") or len(drill) != 1:
                continue
            x, y = pad_center(at, pad)
            holes.append(
                {
                    "x_mm": round(x - left, 6),
                    "y_mm": round(y - top, 6),
                    "diameter_mm": drill[0],
                }
            )
    return {
        "width_mm": round(right - left, 6),
        "height_mm": round(bottom - top, 6),
        "round_drills": holes,
    }, (left, top)


def read_document(path: Path, kind: str) -> list:
    """读取 KiCad 原生文档并核对根节点，拒绝空文件和截断的图纸。

    Args:
        path: 原理图或板文件路径。
        kind: 预期的原生根节点名称。

    Returns:
        已解析的 S 表达式列表。

    Raises:
        ValueError: 文件语法或根节点类型错误。
    """
    label = "板文件" if kind == "kicad_pcb" else "原理图"
    try:
        root = sexpdata.loads(path.read_text(encoding="utf-8"), nil=None, true=None)
    except (
        AssertionError,
        IndexError,
        sexpdata.ExpectClosingBracket,
        sexpdata.ExpectNothing,
        sexpdata.ExpectSExp,
    ) as exc:
        raise ValueError(f"{label}语法错误 {path.name}") from exc
    if not isinstance(root, list) or not root or str(root[0]) != kind:
        raise ValueError(f"无效的 KiCad {label} {path.name}")
    return root


def board_data(path: Path, include_fills: bool = False) -> BoardData:
    """解析 PCB 实际板框、钻孔、焊盘、封装姿态、走线与过孔。

    Args:
        path: 保存后的原生板文件。
        include_fills: 按需回读实际填充多边形，默认只返回铜区轮廓。

    Returns:
        按位号和网络索引的板图事实，位置和线宽单位为毫米。

    Raises:
        ValueError: 文件结构异常、位号重复或同号焊盘分属多个网络。
    """
    root = read_document(path, "kicad_pcb")
    names = {n[1]: str(n[2]) for n in children(root, "net") if len(n) > 2}

    def net_name(item: list) -> str:
        """将 KiCad 10 网名和旧版数字网号统一为字符串。

        Args:
            item: 焊盘、过孔、铜区或走线节点。

        Returns:
            实际网络名，空字符串表示未分配网络。
        """
        net = fields(item, "net")
        if not net:
            return ""
        if len(net) > 1 or isinstance(net[0], str):
            return str(net[-1])
        return names.get(net[0], "")

    pads: dict[str, str | None] = {}
    centers: dict[str, list[list[float]]] = {}
    parts: dict[str, dict] = {}
    footprints = children(root, "footprint")
    mechanical, origin = _mechanical_data(root, footprints)
    for fp in footprints:
        properties = {p[1]: p[2] for p in children(fp, "property")}
        ref = properties.get("Reference")
        if not ref or ref in parts:
            raise ValueError(f"封装位号缺失或重复 {ref}")
        parts[ref] = {
            "footprint": fp[1],
            "value": properties.get("Value", ""),
            "at": fields(fp, "at"),
            "layer": fields(fp, "layer")[0],
        }
        if origin is not None:
            parts[ref]["board_mm"] = [
                round(v - o, 6) for v, o in zip(parts[ref]["at"][:2], origin, strict=True)
            ]
        for pad in children(fp, "pad"):
            if not pad[1]:
                continue
            key = f"{ref}.{pad[1]}"
            net = net_name(pad)
            if key in pads and pads[key] != net:
                raise ValueError(f"同号焊盘网络不一致 {key}")
            pads[key] = net
            if parts[ref]["at"] and fields(pad, "at"):
                centers.setdefault(key, []).append(pad_center(parts[ref]["at"], pad))
    vias = children(root, "via")
    tracks = children(root, "segment") + children(root, "arc")
    copper = [row[1] for row in fields(root, "layers") if str(row[1]).endswith(".Cu")]
    data: BoardData = {
        "sha256": digest(path),
        "copper_layers": copper,
        "capabilities": {"tracks_mm": True, "filled_copper": True},
        "mechanical": mechanical,
        "footprints": parts,
        "pads": pads,
        "pad_centers_mm": {key: sorted(points) for key, points in centers.items()},
        "via_count": dict(Counter(net_name(via) for via in vias)),
        "vias": [{"net": net_name(v), "at": fields(v, "at")} for v in vias],
        "tracks": [
            {
                "net": net_name(t),
                **{key: fields(t, key) for key in ("start", "mid", "end", "width", "layer")},
            }
            for t in tracks
        ],
        "zones": [
            {
                "net": net_name(z),
                "layers": fields(z, "layers") or fields(z, "layer"),
                "filled": bool(children(z, "filled_polygon")),
                "outlines": [
                    [
                        point[1:]
                        for points in children(polygon, "pts")
                        for point in children(points, "xy")
                    ]
                    for polygon in children(z, "polygon")
                ],
            }
            for z in children(root, "zone")
        ],
    }
    if include_fills:
        data["filled_copper"] = [
            {
                "net": net_name(zone),
                "layer": (fields(fill, "layer") or fields(zone, "layer") or [None])[0],
                "points": [point[1:] for point in children(points, "xy")],
            }
            for zone in children(root, "zone")
            for fill in children(zone, "filled_polygon")
            for points in children(fill, "pts")
        ]
    return data


def native_check(path: Path) -> dict:
    """执行 ERC 或带原理图一致性的 DRC，保留原生问题定位。

    Args:
        path: 原理图或板文件的路径。

    Returns:
        检查类型、状态、版本、错误及警告数量和问题明细。

    Raises:
        ValueError: KiCad 执行失败或报告缺少必要检查项。
    """
    pcb = path.suffix == ".kicad_pcb"
    args = ["pcb", "drc", "--schematic-parity", "--refill-zones"] if pcb else ["sch", "erc"]
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "report.json"
        run(*args, "--format", "json", "-o", dest, path)
        report = json.loads(dest.read_bytes())
    try:
        if pcb:
            groups = {
                key: report[key] for key in ("violations", "unconnected_items", "schematic_parity")
            }
        else:
            groups = {sheet["path"]: sheet["violations"] for sheet in report["sheets"]}
        if not groups:
            raise KeyError("sheets")
        issues = [dict(issue, group=group) for group, rows in groups.items() for issue in rows]
        counts = Counter(i["severity"] for i in issues)
    except (KeyError, TypeError) as exc:
        raise ValueError(f"原生检查报告不完整 {exc}") from exc
    # KiCad 会把部分缺失封装列为警告，工程一致性仍应判为失败。
    failed = counts["error"] or (
        pcb and (groups["unconnected_items"] or groups["schematic_parity"])
    )
    return {
        "check": args[1],
        "version": report.get("kicad_version"),
        "errors": counts["error"],
        "warnings": counts["warning"],
        "issues": issues,
        "status": "fail" if failed else "pass",
    }
