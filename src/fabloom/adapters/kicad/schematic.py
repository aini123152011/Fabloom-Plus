"""从 KiCad 原理图及层次子页提取毫米制图面几何。"""

import math
from pathlib import Path
from typing import Any

from ...core import closed_box, segment_dividers
from .read import children, fields, read_document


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
    root = read_document(resolved, "kicad_sch")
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
