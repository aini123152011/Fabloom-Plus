"""导出 KiCad 图面并按整页、指定矩形或功能分区渲染 PNG。"""

import math
import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import resvg_py

from . import run
from .read import board_data


def _write_png(root: ET.Element, png: Path, width: float, height: float) -> None:
    """按固定的最长边像素数渲染当前 SVG 视窗。

    Args:
        root: 原生 SVG 根节点，视窗已按裁剪范围设定。
        png: 输出图片路径。
        width: 视窗宽度，单位毫米。
        height: 视窗高度，单位毫米。
    """
    # KiCad 使用毫米作为尺寸单位，必须给出非零 DPI 才能得到像素尺寸。
    png.write_bytes(
        resvg_py.svg_to_bytes(
            svg_string=ET.tostring(root, encoding="unicode"),
            width=max(1, round(2100 * min(1, width / height))),
            background="white",
            dpi=96,
        )
    )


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
        _write_png(root, png, w, h)
        outputs.append(str(png))
    if not outputs:
        raise ValueError("KiCad 没有生成 SVG 图纸。")
    return outputs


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
        source_svg = svg_by_stem.get(stem)
        if source_svg is None:
            if len(svgs) != 1 or (sheet_name and sheet_name != path.name):
                raise ValueError(f"无法唯一匹配分区所属图页 {sheet_name}，请核对 SVG 文件名。")
            source_svg = svgs[0]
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
        _write_png(root, png, width, height)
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
