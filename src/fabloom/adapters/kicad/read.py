"""从 KiCad XML、板文件和原生检查报告提取可复核的设计事实。"""

import json
import math
import re
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import resvg_py
import sexpdata

from ...core import closed_box, digest, segment_dividers
from . import run


def schematic_data(path: Path) -> dict:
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


def mechanical_data(root: list) -> dict | None:
    """读取板框尺寸和圆形钻孔，按机械契约的左上角原点对齐。

    Args:
        root: 已解析的 KiCad 板文件根节点。

    Returns:
        毫米制板宽、板高和候选孔位。缺少板框时返回空值，复杂轮廓交由人工复核。
    """
    edges = [
        item
        for item in root[1:]
        if isinstance(item, list) and item and fields(item, "layer") == ["Edge.Cuts"]
    ]
    footprints = children(root, "footprint")
    if any(
        fields(item, "layer") == ["Edge.Cuts"]
        for fp in footprints
        for item in fp[2:]
        if isinstance(item, list) and item
    ):
        return {"manual_review": "板框包含封装内图元，请在 KiCad 中复核外形和孔位。"}
    if not edges:
        return None
    bounds = rectangular_bounds(edges)
    if bounds is None:
        return {"manual_review": "请复核板框闭合情况及非标准矩形的外形和孔位。"}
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
    }


def _read_document(path: Path, kind: str) -> list:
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


def board_data(path: Path, include_fills: bool = False) -> dict:
    """解析 PCB 实际板框、钻孔、焊盘、封装姿态、走线与过孔。

    Args:
        path: 保存后的原生板文件。
        include_fills: 按需回读实际填充多边形，默认只返回铜区轮廓。

    Returns:
        按位号和网络索引的板图事实，位置和线宽单位为毫米。

    Raises:
        ValueError: 文件结构异常、位号重复或同号焊盘分属多个网络。
    """
    root = _read_document(path, "kicad_pcb")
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

    pads: dict[str, str] = {}
    centers: dict[str, list[list[float]]] = {}
    parts: dict[str, dict] = {}
    for fp in children(root, "footprint"):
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
    mechanical = mechanical_data(root)
    if mechanical and "width_mm" in mechanical:
        # 只对前面已确认的矩形边界换算坐标，异形板交由机械复核。
        edges = [
            item
            for item in root[1:]
            if isinstance(item, list) and item and fields(item, "layer") == ["Edge.Cuts"]
        ]
        bounds = rectangular_bounds(edges)
        if bounds:
            for part in parts.values():
                part["board_mm"] = [
                    round(v - o, 6) for v, o in zip(part["at"][:2], bounds[:2], strict=True)
                ]
    copper = [row[1] for row in fields(root, "layers") if str(row[1]).endswith(".Cu")]
    return {
        "sha256": digest(path),
        "copper_layers": copper,
        **(
            {
                "filled_copper": [
                    {
                        "net": net_name(zone),
                        "layer": (fields(fill, "layer") or fields(zone, "layer") or [None])[0],
                        "points": [point[1:] for point in children(points, "xy")],
                    }
                    for zone in children(root, "zone")
                    for fill in children(zone, "filled_polygon")
                    for points in children(fill, "pts")
                ]
            }
            if include_fills
            else {}
        ),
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


def render(path: Path, folder: Path, side: str, region: list[float] | None = None) -> list[str]:
    """用 KiCad 输出矢量图并按实际图幅渲染 PNG。

    Args:
        path: 原生图纸或板文件。
        folder: 本次导图的独立输出目录。
        side: schematic 表示原理图，front 或 back 表示板面。
        region: 可选的图幅左上角相对坐标、宽度和高度，单位为毫米。

    Returns:
        按页排序的 PNG 路径，完整 SVG 保存在同目录。

    Raises:
        ValueError: 图面未知、裁剪越界、图幅异常或导出失败。
    """
    folder.mkdir(parents=True, exist_ok=False)
    if side == "schematic":
        run("sch", "export", "svg", "-o", folder, path)
    elif side in ("front", "back", "inner1", "inner2"):
        prefix = "F" if side == "front" else "B"
        layers = f"{prefix}.Cu,{prefix}.SilkS,Edge.Cuts"
        if side.startswith("inner"):
            inner = f"In{side[-1]}.Cu"
            if inner not in board_data(path)["copper_layers"]:
                raise ValueError(f"当前板缺少内层 {inner}。")
            layers = f"{inner},Edge.Cuts"
        mirror = ["--mirror"] if side == "back" else []
        run(
            "pcb",
            "export",
            "svg",
            "--mode-single",
            "--page-size-mode",
            "2",
            "--exclude-drawing-sheet",
            "--layers",
            layers,
            *mirror,
            "-o",
            folder / f"{side}.svg",
            path,
        )
    else:
        raise ValueError("图面应为 schematic、front、inner1、inner2 或 back。")
    outputs: list[str] = []
    for svg in sorted(folder.glob("*.svg")):
        root = ET.parse(svg).getroot()
        x, y, w, h = map(float, root.attrib["viewBox"].split())
        if region is not None:
            if len(region) != 4 or not all(map(math.isfinite, region)):
                raise ValueError("裁剪范围需要四个有限数值。")
            left, top, width, height = region
            if (
                min(left, top) < 0
                or min(width, height) <= 0
                or left + width > w
                or top + height > h
            ):
                raise ValueError(f"裁剪范围超出图幅 {w} × {h} mm。")
            root.set("viewBox", f"{x + left} {y + top} {width} {height}")
            root.set("width", f"{width}mm")
            root.set("height", f"{height}mm")
            w, h = width, height
        if min(w, h) <= 0:
            raise ValueError("原生 SVG 图幅无效。")
        png = svg.with_suffix(".png")
        # KiCad 使用毫米作为尺寸单位，必须给出非零 DPI 才能得到像素尺寸。
        png.write_bytes(
            resvg_py.svg_to_bytes(
                svg_string=ET.tostring(root, encoding="unicode"),
                width=max(1, round(2100 * min(1, w / h))),
                background="white",
                dpi=96,
            )
        )
        outputs.append(str(png))
    if not outputs:
        raise ValueError("KiCad 没有生成 SVG 图纸。")
    return outputs


def _stroke_style(node: list) -> str:
    """把 KiCad 图形线型归类为虚线或实线。

    Args:
        node: 包含 stroke 子节点的图形表达式。

    Returns:
        dashed 表示虚线或点划线，solid 表示实线或默认线型。
    """
    strokes = children(node, "stroke")
    raw = (
        str(fields(strokes[0], "type")[0]).lower() if strokes and fields(strokes[0], "type") else ""
    )
    return "dashed" if any(token in raw for token in ("dash", "dot")) else "solid"


def _parse_kicad_sheet(
    path: Path, root_dir: Path, visited: set[Path], pages: list[dict[str, Any]], missing: list[str]
) -> None:
    """递归解析 KiCad 顶层与层次子页中的符号、分区框、分隔线与文本。

    Args:
        path: 当前原理图文件路径。
        root_dir: 工程硬件根目录，用于限制子页不越界。
        visited: 已访问的规范路径集合，防止循环引用。
        pages: 按层次遍历顺序追加的页面几何摘要列表。
        missing: 无法纳入当前工程复核的子页及原因。
    """
    resolved = path.resolve()
    if resolved in visited:
        return
    visited.add(resolved)
    if not resolved.is_relative_to(root_dir):
        missing.append(f"原理图子页 {path.name} 位于硬件目录之外，无法核对版本。")
        return
    rel_name = resolved.relative_to(root_dir).as_posix()
    if not resolved.is_file():
        missing.append(f"缺少原理图文件 {rel_name}。")
        return
    root = _read_document(resolved, "kicad_sch")
    paper_fields = fields(root, "paper")
    paper = str(paper_fields[0]) if paper_fields else None
    tb_nodes = children(root, "title_block")
    title_block: dict[str, Any] | None = None
    if tb_nodes:
        tb = tb_nodes[0]
        comments = {
            str(item[1]): str(item[2]).strip() for item in children(tb, "comment") if len(item) >= 3
        }
        title_block = {
            "visible": True,
            "title": str(fields(tb, "title")[0]).strip() if fields(tb, "title") else "",
            "rev": str(fields(tb, "rev")[0]).strip() if fields(tb, "rev") else "",
            "date": str(fields(tb, "date")[0]).strip() if fields(tb, "date") else "",
            "company": str(fields(tb, "company")[0]).strip() if fields(tb, "company") else "",
            "author": comments.get("1", ""),
            "reviewer": comments.get("2", ""),
        }
    symbols: list[dict[str, Any]] = []
    for sym in children(root, "symbol"):
        lib_fields = fields(sym, "lib_id")
        at = fields(sym, "at")
        if not lib_fields or len(at) < 2:
            continue
        lib_id = str(lib_fields[0])
        props = {str(prop[1]): str(prop[2]) for prop in children(sym, "property") if len(prop) >= 3}
        ref = props.get("Reference", "")
        value = props.get("Value", "")
        is_power = ref.startswith("#") or lib_id.lower().startswith("power:")
        upper = f"{lib_id} {value}".upper()
        is_ground = is_power and any(
            token in upper for token in ("GND", "VSS", "EARTH", "DGND", "AGND", "PGND")
        )
        symbols.append(
            {
                "ref": ref,
                "lib_id": lib_id,
                "at": [round(float(at[0]), 3), round(float(at[1]), 3)],
                "angle": float(at[2]) if len(at) > 2 else 0.0,
                "is_power": is_power,
                "is_ground": is_ground,
                "power_role": "ground" if is_ground else ("supply" if is_power else None),
            }
        )
    texts: list[dict[str, Any]] = []
    for kind in ("text", "label", "global_label", "hierarchical_label"):
        for node in children(root, kind):
            at = fields(node, "at")
            if len(node) >= 2 and len(at) >= 2:
                texts.append(
                    {
                        "kind": kind,
                        "text": str(node[1]),
                        "at": [round(float(at[0]), 3), round(float(at[1]), 3)],
                    }
                )
    boxes: list[dict[str, Any]] = []
    for rect in children(root, "rectangle"):
        start = fields(rect, "start")
        end = fields(rect, "end")
        if len(start) >= 2 and len(end) >= 2:
            x1, x2 = sorted((float(start[0]), float(end[0])))
            y1, y2 = sorted((float(start[1]), float(end[1])))
            if x2 - x1 >= 25.0 and y2 - y1 >= 18.0:
                boxes.append(
                    {
                        "bounds": [round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)],
                        "style": _stroke_style(rect),
                        "title": None,
                    }
                )
    dividers: list[dict[str, Any]] = []
    for poly in children(root, "polyline"):
        points = [
            (float(xy[1]), float(xy[2]))
            for pts in children(poly, "pts")
            for xy in children(pts, "xy")
            if len(xy) >= 3
        ]
        if len(points) < 2:
            continue
        style = _stroke_style(poly)
        if len(points) >= 4 and math.dist(points[0], points[-1]) <= 1e-3:
            bounds = closed_box(points)
            if bounds:
                boxes.append({"bounds": bounds, "style": style, "title": None})
            continue
        dividers.extend(segment_dividers(points, style))
    # 匹配每个分区框顶部或左上角的说明文本作为分区标题。
    for box in boxes:
        x1, y1, x2, y2 = box["bounds"]
        candidates = [
            item
            for item in texts
            if item["kind"] == "text"
            and item["text"].strip()
            and x1 - 5.0 <= item["at"][0] <= x2
            and y1 - 8.0 <= item["at"][1] <= min(y2, y1 + 22.0)
        ]
        if candidates:
            candidates.sort(key=lambda item: (item["at"][1], item["at"][0]))
            box["title"] = candidates[0]["text"].splitlines()[0].strip()
    pages.append(
        {
            "name": rel_name,
            "paper": paper,
            "title_block": title_block,
            "symbols": symbols,
            "boxes": boxes,
            "dividers": dividers,
            "texts": texts,
        }
    )
    for sheet in children(root, "sheet"):
        props = {
            str(prop[1]): str(prop[2]) for prop in children(sheet, "property") if len(prop) >= 3
        }
        filename = props.get("Sheetfile") or props.get("Sheet file")
        if not filename:
            missing.append(f"原理图 {rel_name} 的层次子页缺少文件名。")
            continue
        _parse_kicad_sheet(resolved.parent / filename, root_dir, visited, pages, missing)


def schematic_layout(path: Path) -> dict[str, Any]:
    """解析 KiCad 原生原理图及其子页的符号、分区框、分隔线与文本坐标。

    Args:
        path: 顶层 `.kicad_sch` 路径。

    Returns:
        逐页符号、分区框、分隔线与文本几何信息（毫米）及缺失的层次子页。

    Raises:
        ValueError: 原理图语法或根节点类型错误。
    """
    pages: list[dict[str, Any]] = []
    missing: list[str] = []
    _parse_kicad_sheet(path, path.resolve().parent, set(), pages, missing)
    return {"eda": "kicad", "sheets": pages, "missing": missing}


def render_zones(
    path: Path, folder: Path, zones: list[dict[str, Any]], margin_mm: float = 4.0
) -> list[dict[str, Any]]:
    """导出原理图 SVG 后按给定分区边界自动裁剪局部高清 PNG。

    Args:
        path: KiCad 顶层原理图路径。
        folder: 本次导图的独立输出目录。
        zones: 分区列表，每项至少包含 bounds ([x1, y1, x2, y2])，可选 title、name、sheet。
        margin_mm: 分区框外扩的裁剪边距，单位为毫米。

    Returns:
        包含分区标识、边界和对应 PNG 文件路径的列表。

    Raises:
        ValueError: KiCad 导出 SVG 失败或图幅无效。
    """
    folder.mkdir(parents=True, exist_ok=False)
    run("sch", "export", "svg", "-o", folder, path)
    svgs = sorted(folder.glob("*.svg"))
    if not svgs:
        raise ValueError("KiCad 没有生成 SVG 图纸。")
    svg_by_stem = {svg.stem: svg for svg in svgs}
    outputs: list[dict[str, Any]] = []
    for index, zone in enumerate(zones, 1):
        sheet_name = str(zone.get("sheet") or "")
        stem = Path(sheet_name).stem if sheet_name else ""
        source_svg = svg_by_stem.get(stem, svgs[0])
        root = ET.parse(source_svg).getroot()
        vx, vy, vw, vh = map(float, root.attrib["viewBox"].split())
        if min(vw, vh) <= 0:
            raise ValueError("原生 SVG 图幅无效。")
        x1, y1, x2, y2 = (float(value) for value in zone["bounds"])
        left = max(0.0, x1 - margin_mm - vx)
        top = max(0.0, y1 - margin_mm - vy)
        right = min(vw, x2 + margin_mm - vx)
        bottom = min(vh, y2 + margin_mm - vy)
        width, height = right - left, bottom - top
        if min(width, height) <= 0:
            continue
        root.set("viewBox", f"{vx + left} {vy + top} {width} {height}")
        root.set("width", f"{width}mm")
        root.set("height", f"{height}mm")
        raw_label = str(zone.get("name") or zone.get("title") or f"zone-{index}")
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_label).strip("_") or f"zone_{index}"
        png = folder / f"zone-{index:02d}-{safe[:24]}.png"
        png.write_bytes(
            resvg_py.svg_to_bytes(
                svg_string=ET.tostring(root, encoding="unicode"),
                width=max(1, round(2100 * min(1, width / height))),
                background="white",
                dpi=96,
            )
        )
        outputs.append(
            {
                "name": zone.get("name") or f"zone-{index}",
                "title": zone.get("title"),
                "sheet": sheet_name or source_svg.stem,
                "bounds": [round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)],
                "image": str(png),
            }
        )
    return outputs
