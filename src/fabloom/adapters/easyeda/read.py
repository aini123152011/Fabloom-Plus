"""以制造网表、独立清单和原生记录交叉核对专业版工程。"""

from collections import defaultdict
from math import cos, radians, sin
from pathlib import Path
from typing import Any

from ...core import MIL_TO_MM
from ...models import BoardData, SchematicData
from .archive import (
    ComponentIndex,
    check_archive,
    inspect_archive,
    native_documents,
    project_records,
    read_archive,
    read_documents,
)
from .geometry import read_copper
from .netlist import INSTALL, Page, parse_netlist


def easyeda_check(
    manifest: Path, netlist: Path | None = None, archive: Path | None = None
) -> dict[str, Any]:
    """对照专业版导出的原生网表、工程归档与独立清单，逐脚核验。

    Args:
        manifest: 工程、文档、器件和引脚验收清单。
        netlist: 专业版导出的 ENET 2.0 网表。
        archive: 同次保存的 .epro2 工程或包含原生文档的硬件目录。

    Returns:
        器件与引脚差异、逐焊盘检查和原生检查待办。
    """
    target = Page.model_validate_json(manifest.read_bytes())
    if netlist is None or (target.board and archive is None):
        return {
            "status": "missing",
            "install": INSTALL,
            "reason": "请在官方编辑器保存工程，导出 --netlist 文件.enet，核验 PCB 时同时提供 --archive 工程.epro2。",
        }
    actual, sheet = parse_netlist(netlist, target)
    result = sheet["verification"]
    if archive:
        records = (
            read_documents(archive, netlist.stem, target)
            if archive.is_dir()
            else read_archive(archive, target)
        )
        if records is None:
            return {"status": "missing", "reason": "请保存原生图页和 PCB 后重新导出制造网表。"}
        review = check_archive(target, records, actual)
        result["issues"].extend(review.pop("issues"))
        review.pop("components")
        result.update(review)
        if result["issues"]:
            result["status"] = "fail"
    elif result["status"] == "pass":
        result.update(
            status="manual_review",
            drc={"status": "missing"},
            manual_review=["请在官方编辑器复核原生检查和图面。"],
        )
    return result


def check_export(manifest: Path, directory: Path, name: str) -> dict[str, Any]:
    """按产品名称核验暂存的制造网表和本次选中的原生文档。

    Args:
        manifest: 逐脚验收清单。
        directory: 只包含本轮待核文件的临时目录。
        name: 专业版产品名。

    Returns:
        制造网表与原生记录的逐项核验结果或缺件提示。
    """
    netlist = directory / f"{name}.enet"
    documents = directory if native_documents(directory, name) else None
    return easyeda_check(manifest, netlist if netlist.is_file() else None, documents)


def _pcb_geometry(records: dict[str, dict], pcb: ComponentIndex, include_fills: bool) -> BoardData:
    """按嘉立创的底面镜像和旋转顺序计算板上焊盘位置。

    Args:
        records: 原生文档和封装库记录，长度单位为 mil。
        pcb: 已核对位号的 PCB 实例和属性索引。
        include_fills: 是否展开实填铜顶点。

    Returns:
        毫米制焊盘中心、板框、封装、过孔和走线记录。复杂板框留给人工测量。
    """
    attrs = pcb.attributes
    centers: dict[str, list[list[float]]] = defaultdict(list)
    footprints = {}
    outlines = [obj["path"] for obj in records["PCB.POLY"].values() if obj.get("layerId") == 11]
    mechanical: dict[str, Any] = {"manual_review": "请在嘉立创核对非矩形轮廓和孔位。"}
    origin = None
    if (
        len(outlines) == 1
        and len(outlines[0]) == 7
        and outlines[0][0] == "R"
        and outlines[0][5] == 0
    ):
        _, left, top, width, height, _, radius = outlines[0]
        origin = (left, top)
        mechanical = dict(
            width_mm=round(width * MIL_TO_MM, 5),
            height_mm=round(height * MIL_TO_MM, 5),
            radius_mm=round(radius * MIL_TO_MM, 5),
            # 独立安装孔是板级非金属化焊盘，封装内的引脚焊盘另行解析。
            round_drills=[
                {
                    "x_mm": round((pad["centerX"] - left) * MIL_TO_MM, 6),
                    "y_mm": round((top - pad["centerY"]) * MIL_TO_MM, 6),
                    "diameter_mm": round(hole["width"] * MIL_TO_MM, 6),
                }
                for pad in records.get("PCB.PAD", {}).values()
                if pad.get("plated") is False
                and (hole := pad.get("hole"))
                and hole.get("holeType") == "ROUND"
                and hole.get("width", 0) > 0
                and hole["width"] == hole.get("height", hole["width"])
            ],
        )
    for key, obj in records["PCB.COMPONENT"].items():
        ref = attrs[key]["Designator"]
        x, y, angle = obj["x"], obj["y"], radians(obj["angle"])
        footprints[ref] = {
            "layer": obj["layerId"],
            "angle": obj["angle"],
            "origin_mm": [x * MIL_TO_MM, y * MIL_TO_MM],
            "board_mm": [(x - origin[0]) * MIL_TO_MM, (origin[1] - y) * MIL_TO_MM]
            if origin
            else None,
        }
        for pad in records.get(f"pads.{attrs[key].get('Footprint')}", {}).values():
            dx, dy = pad["centerX"], pad["centerY"]
            if obj["layerId"] == 2:
                dy = -dy
            px = x + dx * cos(angle) - dy * sin(angle)
            py = y + dx * sin(angle) + dy * cos(angle)
            centers[f"{ref}.{pad['num']}"].append([px * MIL_TO_MM, py * MIL_TO_MM])
    pads: dict[str, str | None] = {}
    for part in pcb.native["components"]:
        for pad in part["pads"]:
            key = f"{part['designator']}.{pad['padNumber']}"
            net = pad["net"] or None
            if key in pads and pads[key] != net:
                raise ValueError(f"同号实体焊盘网络冲突 {key}")
            pads[key] = net
    board: BoardData = {
        "pads": pads,
        "pad_centers_mm": dict(centers),
        "coordinate_step_mm": 0.0001 * MIL_TO_MM,
        "footprints": footprints,
        "mechanical": mechanical,
        # 保留原生图元供快照比较。只有完成单位、层名和曲线转换的几何才能参与量测。
        "capabilities": {"tracks_mm": False, "filled_copper": False},
        "tracks": [*records["PCB.LINE"].values(), *records["PCB.ARC"].values()],
        "vias": list(records["PCB.VIA"].values()),
        "via_count": {},
        "copper_layers": [],
        "zones": list(records["PCB.POUR"].values()),
    }
    read_copper(records, board, include_fills)
    return board


def inspect_project(
    root: Path, name: str, *, include_fills: bool = False, manifest: Path | None = None
) -> tuple[SchematicData | None, BoardData | None]:
    """交叉核对独立清单、原生网表和专业版保存的板文件。

    Args:
        root: 产品目录，原生目录优先于同名归档。
        name: 产品名称。
        include_fills: 是否返回实填铜多边形，默认关闭。
        manifest: 旧版快照的图页定位清单，默认使用工程内的清单。

    Returns:
        通用原理图和板数据。缺少对应证据时返回空值。

    Raises:
        ValueError: 原生记录损坏、跨工程混用或引脚实例不匹配。
    """
    sources = project_records(root, name, manifest=manifest)
    if sources is None:
        return None, None
    page, netlist, records = sources
    actual, sheet = parse_netlist(netlist, page) if netlist.is_file() else (None, None)
    if records is None:
        return sheet, None
    review, pcb = inspect_archive(page, records, actual)
    if sheet is not None:
        sheet["instances"] = review["issues"]
    if pcb is None:
        return sheet, None
    try:
        board = _pcb_geometry(records, pcb, include_fills)
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("专业版 PCB 缺少封装坐标、层或焊盘几何数据。") from exc
    board["verification"] = review["board"]
    return sheet, board
