"""提取专业版逐页原理图分区、标题与图形坐标。"""

from collections import defaultdict
from math import hypot
from pathlib import Path
from typing import Any

from ...core import EASYEDA_SCH_UNIT_MM, closed_box, segment_dividers
from .archive import project_records


def _easyeda_style(row: dict[str, Any]) -> str:
    """把嘉立创图形线型归类为虚线或实线。

    Args:
        row: 原生图形记录。

    Returns:
        dashed 表示虚线或点划线，solid 表示实线或默认线型。
    """
    raw = str(row.get("strokeStyle") or "").lower()
    dashed = {"1", "2", "3", "dash", "dashed", "dot", "dash_dot", "short_dash", "long_dash"}
    return "dashed" if raw in dashed else "solid"


def _schematic_sheet(uid: str, records: dict[str, dict]) -> dict[str, Any]:
    """提取单张专业版原理图页中的符号、分区框、分隔线与文本坐标。

    Args:
        uid: 原理图页唯一编号。
        records: 归档或原生文档记录集，原理图单位为 10 mil（0.254 mm）。

    Returns:
        与 KiCad 同构的毫米制单页原理图几何数据。
    """
    scale = EASYEDA_SCH_UNIT_MM
    prefix = f"SCH_SHEET.{uid}"
    attrs: dict[str, dict[str, Any]] = defaultdict(dict)
    for attr in records.get(f"{prefix}.ATTR", {}).values():
        attrs[str(attr.get("parentId", ""))][str(attr.get("key", ""))] = attr.get("value")
    symbols: list[dict[str, Any]] = []
    paper: str | None = None
    title_block: dict[str, Any] | None = None
    for key, obj in records.get(f"{prefix}.COMPONENT", {}).items():
        part_attrs = attrs.get(key, {})
        raw_device = str((obj.get("attrs") or {}).get("DeviceName") or "")
        if "Drawing-Symbol" in raw_device:
            paper = raw_device
            title_block = {
                "visible": str(part_attrs.get("Title Block", "1")).strip() != "0",
                "title": str(
                    part_attrs.get("Name") or part_attrs.get("@Project Name") or ""
                ).strip(),
                "rev": str(part_attrs.get("Version") or "").strip(),
                "date": str(
                    part_attrs.get("@Update Date") or part_attrs.get("@Create Date") or ""
                ).strip(),
                "company": str(part_attrs.get("Company") or "").strip(),
                "author": str(part_attrs.get("Drawed") or "").strip(),
                "reviewer": str(part_attrs.get("Reviewed") or "").strip(),
                "part_number": str(part_attrs.get("Part Number") or "").strip(),
                "sheet_no": str(part_attrs.get("@Page No") or "").strip(),
                "sheet_count": str(part_attrs.get("@Page Count") or "").strip(),
            }
            continue
        ref = str(part_attrs.get("Designator") or "")
        supplier = str(part_attrs.get("Supplier Part") or "")
        global_net = part_attrs.get("Global Net Name")
        name = str(global_net or part_attrs.get("Name") or obj.get("partId") or "")
        if not ref and not supplier and not global_net:
            continue
        is_power = not supplier and (
            ref.startswith("#")
            or not ref
            or any(token in name.upper() for token in ("GND", "VCC", "VDD", "NETFLAG", "POWER"))
        )
        upper = f"{ref} {name}".upper()
        is_ground = is_power and any(
            token in upper for token in ("GND", "VSS", "DGND", "AGND", "PGND")
        )
        symbols.append(
            {
                "ref": ref or name,
                "lib_id": str(obj.get("partId") or name),
                "at": [
                    round(float(obj.get("x", 0.0)) * scale, 3),
                    round(float(obj.get("y", 0.0)) * scale, 3),
                ],
                "angle": float(obj.get("rotation", obj.get("angle", 0.0)) or 0.0),
                "is_power": is_power,
                "is_ground": is_ground,
                "power_role": "ground" if is_ground else ("supply" if is_power else None),
            }
        )
    texts: list[dict[str, Any]] = []
    for tag in ("TEXT", "STRING"):
        for item in records.get(f"{prefix}.{tag}", {}).values():
            value = str(item.get("value") or item.get("text") or "").strip()
            if not value or "x" not in item or "y" not in item:
                continue
            texts.append(
                {
                    "kind": "text",
                    "text": value,
                    "at": [
                        round(float(item["x"]) * scale, 3),
                        round(float(item["y"]) * scale, 3),
                    ],
                }
            )
    boxes: list[dict[str, Any]] = []
    for rect in records.get(f"{prefix}.RECT", {}).values():
        if rect.get("partId"):
            continue
        if all(field in rect for field in ("dotX1", "dotY1", "dotX2", "dotY2")):
            x1, x2 = sorted((float(rect["dotX1"]) * scale, float(rect["dotX2"]) * scale))
            y1, y2 = sorted((float(rect["dotY1"]) * scale, float(rect["dotY2"]) * scale))
        elif all(field in rect for field in ("x", "y", "width", "height")):
            x1 = float(rect["x"]) * scale
            y1 = float(rect["y"]) * scale
            x2 = x1 + float(rect["width"]) * scale
            y2 = y1 + float(rect["height"]) * scale
            x1, x2 = sorted((x1, x2))
            y1, y2 = sorted((y1, y2))
        else:
            continue
        if x2 - x1 >= 25.0 and y2 - y1 >= 18.0:
            boxes.append(
                {
                    "bounds": [round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)],
                    "style": _easyeda_style(rect),
                    "title": None,
                }
            )
    dividers: list[dict[str, Any]] = []
    for poly in records.get(f"{prefix}.POLY", {}).values():
        if poly.get("partId"):
            continue
        raw_pts = poly.get("points") or []
        points = [
            (float(pt["x"]) * scale, float(pt["y"]) * scale)
            for pt in raw_pts
            if isinstance(pt, dict) and "x" in pt and "y" in pt
        ]
        if len(points) < 2:
            continue
        style = _easyeda_style(poly)
        is_closed = bool(poly.get("closed")) or (
            len(points) >= 4
            and hypot(points[0][0] - points[-1][0], points[0][1] - points[-1][1]) <= 1e-3
        )
        if is_closed and len(points) >= 4:
            bounds = closed_box(points)
            if bounds:
                boxes.append({"bounds": bounds, "style": style, "title": None})
            continue
        dividers.extend(segment_dividers(points, style))
    for line in records.get(f"{prefix}.LINE", {}).values():
        # 带 lineGroup 的线段属于电气导线，图形分隔线不归属导线组。
        if line.get("lineGroup") or line.get("partId"):
            continue
        if not all(field in line for field in ("startX", "startY", "endX", "endY")):
            continue
        sx, sy = float(line["startX"]) * scale, float(line["startY"]) * scale
        ex, ey = float(line["endX"]) * scale, float(line["endY"]) * scale
        dividers.extend(segment_dividers([(sx, sy), (ex, ey)], _easyeda_style(line)))
    # 原生归档的纵坐标方向与编辑器 API 相反。优先选框内的标题，避免串入相邻框。
    for box in boxes:
        x1, y1, x2, y2 = box["bounds"]
        top, direction = (y1, 1) if y1 < 0 else (y2, -1)
        candidates = [
            item
            for item in texts
            if x1 - 5.0 <= item["at"][0] <= x2
            and -12 <= direction * (item["at"][1] - top) <= min(22.0, y2 - y1)
        ]
        if candidates:
            candidates.sort(
                key=lambda item: (
                    not y1 <= item["at"][1] <= y2,
                    abs(item["at"][1] - top),
                    item["at"][0],
                )
            )
            box["title"] = candidates[0]["text"].splitlines()[0].strip()
    return {
        "name": uid,
        "paper": paper,
        "title_block": title_block,
        "symbols": symbols,
        "boxes": boxes,
        "dividers": dividers,
        "texts": texts,
    }


def schematic_layout(root: Path, name: str) -> dict[str, Any] | None:
    """读取专业版原生原理图或归档中的逐页分区框、分隔线与符号坐标。

    Args:
        root: 产品根目录。
        name: 产品名称。

    Returns:
        与 KiCad 同构的原理图版面结构，缺少清单或原理图时返回空值。
    """
    sources = project_records(root, name)
    if sources is None:
        return None
    page, _, records = sources
    if records is None:
        return None
    return {
        "eda": "easyeda",
        "sheets": [_schematic_sheet(uid, records) for uid in page.sheet_ids()],
    }
