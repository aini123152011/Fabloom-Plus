"""生成与验收版本绑定的离线工程审查、图面预览和交互式装配清单。"""

import base64
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .acceptance import assessment_details, design_revision
from .checks import check_schematic_layout
from .core import PRODUCT_INPUT_DIRS
from .sourcing import Catalog

_MAX_IMAGE_BYTES = 4 * 1024 * 1024
_MAX_VISUALS = 12
_AUDIT_IMAGES = (
    ("schematic.png", "原理图总览"),
    ("front.png", "PCB 顶面"),
    ("back.png", "PCB 底面"),
    ("inner1.png", "内层 In1"),
    ("inner2.png", "内层 In2"),
    ("gerber-top.png", "Gerber 顶层"),
    ("gerber-bottom.png", "Gerber 底层"),
)
_RENDER_PREFIXES = (
    ("schematic", "原理图渲染"),
    ("front", "PCB 顶面渲染"),
    ("back", "PCB 底面渲染"),
    ("inner1", "内层 In1 渲染"),
    ("inner2", "内层 In2 渲染"),
)


def _collect_visuals(project: Path) -> list[dict[str, str]]:
    """收集工程 audit 目录中的视觉审图 PNG 并编码为离线 Data URI。

    Args:
        project: 产品根目录。

    Returns:
        包含标题、相对来源路径和 PNG Data URI 的列表。
    """
    audit = project.resolve() / "audit"
    if not audit.is_dir():
        return []
    candidates: list[tuple[str, Path]] = []
    seen_paths: set[Path] = set()
    for filename, title in _AUDIT_IMAGES:
        image = audit / filename
        if image.is_file():
            candidates.append((title, image))
            seen_paths.add(image.resolve())
    renders = audit / "renders"
    if renders.is_dir():
        for prefix, base_title in _RENDER_PREFIXES:
            folders = sorted(
                (p for p in renders.glob(f"{prefix}-*") if p.is_dir()),
                key=lambda item: item.stat().st_mtime,
                reverse=True,
            )
            if not folders:
                continue
            for png in sorted(folders[0].glob("*.png")):
                resolved = png.resolve()
                if resolved in seen_paths:
                    continue
                label = f"{base_title} · {png.stem}" if png.stem.startswith("zone-") else base_title
                candidates.append((label, png))
                seen_paths.add(resolved)
    visuals: list[dict[str, str]] = []
    for title, path in candidates:
        if len(visuals) >= _MAX_VISUALS:
            break
        raw = path.read_bytes()
        if not raw.startswith(b"\x89PNG") or len(raw) > _MAX_IMAGE_BYTES:
            continue
        encoded = base64.b64encode(raw).decode("ascii")
        visuals.append(
            {
                "title": title,
                "source": path.relative_to(project.resolve()).as_posix(),
                "src": f"data:image/png;base64,{encoded}",
            }
        )
    return visuals


def review_report(project: Path, output: Path) -> dict[str, Any]:
    """导出工程检查、原理图版面核查、视觉审图画廊和通过制造复验的器件定位表。

    Args:
        project: 包含验收计划的产品目录。
        output: 独立的 HTML 文件路径，要求使用新文件名。

    Returns:
        验收状态、版本摘要、报告路径、可定位的贴装件数及嵌入图面数量。

    Raises:
        ValueError: 输出位置无效或生成期间工程发生变化。
        OSError: 目标文件已经存在或无法创建。
    """
    output = output.resolve()
    if output.suffix.lower() != ".html" or any(
        output.is_relative_to((project / folder).resolve()) for folder in PRODUCT_INPUT_DIRS
    ):
        raise ValueError("请选择制造包和验收输入目录以外的新 HTML 文件。")
    if output.exists():
        raise FileExistsError(f"报告已存在 {output}")
    assessment, design = assessment_details(project)
    if not design:
        return assessment
    board = design.get("board") or {}
    schematic_components = (design.get("schematic") or {}).get("components") or {}
    shape = board.get("mechanical") or {}
    placements = []
    if assessment["checks"]["production"]["status"] == "pass" and shape.get("width_mm"):
        catalog = Catalog.model_validate_json((project / "sourcing.json").read_bytes())
        pads: dict[str, list[list[float]]] = {}
        for pin, centers in board["pad_centers_mm"].items():
            pads.setdefault(pin.partition(".")[0], []).extend(centers)
        for code, offer in catalog.offers.items():
            for ref in offer.refs:
                fp = board["footprints"].get(ref, {})
                raw_layer = fp.get("layer")
                side = (
                    "F.Cu"
                    if raw_layer in {"F.Cu", 1}
                    else ("B.Cu" if raw_layer in {"B.Cu", 2} else None)
                )
                board_mm = fp.get("board_mm")
                if not board_mm or side is None:
                    raise ValueError(f"{ref} 缺少可定位的板面坐标。")
                comp_meta = schematic_components.get(ref, {})
                if "at" in fp:
                    # KiCad 坐标纵轴向下，仅需将原点换到板框左上角。
                    ref_pads = [
                        [
                            round(x - fp["at"][0] + board_mm[0], 6),
                            round(y - fp["at"][1] + board_mm[1], 6),
                        ]
                        for x, y in pads.get(ref, [])
                    ]
                    angle = fp["at"][2] if len(fp["at"]) > 2 else 0
                else:
                    # 嘉立创原生坐标纵轴向上，转换到板框左上角时纵轴取反。
                    origin_mm = fp.get("origin_mm") or [0.0, 0.0]
                    ref_pads = [
                        [
                            round(x - origin_mm[0] + board_mm[0], 6),
                            round(origin_mm[1] - y + board_mm[1], 6),
                        ]
                        for x, y in pads.get(ref, [])
                    ]
                    angle = fp.get("angle", 0)
                placements.append(
                    {
                        "ref": ref,
                        "code": code,
                        "mpn": offer.mpn,
                        "value": fp.get("value") or comp_meta.get("value") or "",
                        "footprint": fp.get("footprint") or comp_meta.get("footprint") or "",
                        "at": board_mm,
                        "pads": ref_pads,
                        "side": side,
                        "angle": angle,
                    }
                )
    schematic_layout_report: dict[str, Any] | None = None
    if (project / "product.json").is_file():
        try:
            schematic_layout_report = check_schematic_layout(project)
        except (ValueError, OSError):
            schematic_layout_report = None
    visuals = _collect_visuals(project)
    if design_revision(project) != assessment["revision"]:
        raise ValueError("报告生成期间工程已变化，请重新运行。")
    payload = {
        "name": design["product"],
        "assessment": assessment,
        "schematic_layout": schematic_layout_report,
        "visuals": visuals,
        "parts": placements,
        "width": shape.get("width_mm"),
        "height": shape.get("height_mm"),
    }
    # 转义标签起始符，避免手册原文或器件属性意外终止 JSON 数据块。
    text = json.dumps(payload, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    template = Path(__file__).with_name("report.html").read_text(encoding="utf8")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "report.html"
        stage.write_text(template.replace("__FABLOOM_DATA__", text), encoding="utf8")
        os.link(stage, output)
    return {
        "status": assessment["status"],
        "revision": assessment["revision"],
        "output": str(output),
        "assembly_count": len(placements),
        "visual_count": len(visuals),
        "missing": assessment["missing"],
    }
