"""双 EDA（KiCad 10 与嘉立创 EDA 专业版）统一适配分发层。"""

from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from . import easyeda
from .kicad.read import board_data, native_check, render, render_zones, schematic_data
from .kicad.read import schematic_layout as kicad_schematic_layout

EdaKind = Literal["kicad", "easyeda"]
RenderSide = Literal["schematic", "front", "back", "inner1", "inner2"]


def eda_sources(root: Path, name: str, eda: EdaKind) -> tuple[Path, Path]:
    """按工程 EDA 类型返回原理图与板级主文件的约定路径。

    Args:
        root: 产品根目录。
        name: 产品名称。
        eda: 编辑器标识（kicad 或 easyeda）。

    Returns:
        原理图（或制造网表）路径与 PCB（或工程归档）路径。
    """
    if eda == "easyeda":
        return easyeda.project_sources(root, name)
    base = root.resolve() / "hardware" / name
    return base.with_suffix(".kicad_sch"), base.with_suffix(".kicad_pcb")


def eda_inspect(
    root: Path, name: str, eda: EdaKind, include_fills: bool = False
) -> tuple[dict | None, dict | None]:
    """按工程 EDA 类型回读原生原理图与 PCB 几何数据。

    Args:
        root: 产品根目录。
        name: 产品名称。
        eda: 编辑器标识。
        include_fills: KiCad 读取板文件时是否包含逐层铜皮填充多边形。

    Returns:
        (原理图数据, PCB 数据) 二元组，缺失项为空值。
    """
    if eda == "easyeda":
        return easyeda.inspect_project(root, name)
    sheet, board = eda_sources(root, name, eda)
    schematic = schematic_data(sheet) if sheet.is_file() else None
    pcb = board_data(board, include_fills) if board.is_file() else None
    return schematic, pcb


def eda_schematic_layout(root: Path, name: str, eda: EdaKind) -> dict[str, Any] | None:
    """按工程 EDA 类型提取统一结构的逐页原理图版面与标题栏几何。

    Args:
        root: 产品根目录。
        name: 产品名称。
        eda: 编辑器标识。

    Returns:
        逐页符号、分区框、分隔线、标题栏与文本坐标，缺文件时返回空值。
    """
    if eda == "easyeda":
        return easyeda.schematic_layout(root, name)
    sheet, _ = eda_sources(root, name, eda)
    if not sheet.is_file():
        return None
    return kicad_schematic_layout(sheet)


def eda_render(
    root: Path,
    name: str,
    eda: EdaKind,
    side: RenderSide = "schematic",
    region: list[float] | None = None,
    zones: bool = False,
) -> dict[str, object]:
    """按工程 EDA 类型导出或核对指定图面，支持原理图按分区自动裁图。

    Args:
        root: 产品根目录。
        name: 产品名称。
        eda: 编辑器标识。
        side: schematic、front、back、inner1 或 inner2。
        region: 可选裁剪范围 [左, 上, 宽, 高]，单位为毫米。
        zones: 为真且 side 为 schematic 时按原生分区框裁出局部高清图。

    Returns:
        图面路径、分区列表及复核状态。

    Raises:
        ValueError: 同时传入 zones 与 region，或底层导出参数非法。
    """
    if eda == "easyeda":
        image = root.resolve() / "audit" / f"{side}.png"
        if region or not image.is_file():
            return {"status": "missing", "reason": "请使用嘉立创 EDA 导出对应图面或局部截图。"}
        result: dict[str, object] = {
            "status": "manual_review",
            "images": [str(image)],
            "reason": "请核对导出图与当前文档版本。",
        }
        if zones and side == "schematic":
            geometry = eda_schematic_layout(root, name, eda)
            detected = [
                {"sheet": page["name"], **box}
                for page in (geometry or {}).get("sheets", [])
                for box in page["boxes"]
            ]
            result["zones"] = detected
            if not detected:
                result["hint"] = (
                    "当前原理图尚未检测到分区框，请先按分区规范添加虚线框后在专业版导出高清图。"
                )
        return result
    sheet, pcb = eda_sources(root, name, eda)
    source = sheet if side == "schematic" else pcb
    if not source.is_file():
        return {"status": "missing", "reason": f"缺少 {source.name}"}
    output = root.resolve() / "audit/renders" / f"{side}-{uuid4().hex[:10]}"
    if zones and side == "schematic":
        if region is not None:
            raise ValueError("--zones 与 --region 不能同时使用。")
        geometry = kicad_schematic_layout(source)
        detected = [
            {"sheet": page["name"], "name": box.get("title") or f"zone-{idx}", **box}
            for page in geometry["sheets"]
            for idx, box in enumerate(page["boxes"], 1)
        ]
        if not detected:
            return {
                "status": "missing",
                "reason": "原理图中未检测到分区框，请先绘制虚线矩形分区框或运行 schematic-layout 检查。",
            }
        zone_images = render_zones(source, output, detected)
        return {
            "status": "manual_review",
            "images": [item["image"] for item in zone_images],
            "zones": zone_images,
        }
    return {"status": "manual_review", "images": render(source, output, side, region)}


def kicad_erc(root: Path, name: str) -> dict[str, Any]:
    """执行 KiCad 原生原理图电气规则检查。

    Args:
        root: 产品根目录。
        name: 产品名称。

    Returns:
        原生 ERC 诊断报告，缺少原理图文件时返回 missing。
    """
    sheet, _ = eda_sources(root, name, "kicad")
    if not sheet.is_file():
        return {"status": "missing", "reason": f"缺少 {sheet.name}"}
    return native_check(sheet)
