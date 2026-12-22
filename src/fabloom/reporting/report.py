"""生成与验收版本绑定的离线报告、图面预览和交互式装配清单。"""

import base64
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from ..acceptance import assessment_details
from ..project.revision import PRODUCT_INPUT_DIRS, design_revision
from ..verification.visuals import verified_images
from .assembly import assembly_positions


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
    shape = (design.get("board") or {}).get("mechanical") or {}
    placements = assembly_positions(project, design, assessment["checks"]["production"])
    images, skipped = verified_images(project)
    visuals = [
        {
            "title": title,
            "source": source,
            "src": "data:image/png;base64," + base64.b64encode(raw).decode("ascii"),
        }
        for title, source, raw in images
    ]
    if design_revision(project) != assessment["revision"]:
        raise ValueError("报告生成期间工程已变化，请重新运行。")
    payload = {
        "name": design["product"],
        "assessment": assessment,
        "visuals": visuals,
        "visual_warnings": skipped,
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
        "visual_warnings": skipped,
        "missing": assessment["missing"],
    }
