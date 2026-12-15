"""生成与验收版本绑定的离线工程审查和交互式装配清单。"""

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .acceptance import assessment_details, design_revision
from .sourcing import Catalog


def review_report(project: Path, output: Path) -> dict[str, Any]:
    """导出工程检查、待测项和通过制造复验的器件定位表。

    Args:
        project: 包含验收计划的产品目录。
        output: 独立的 HTML 文件路径，要求使用新文件名。

    Returns:
        验收状态、版本摘要、报告路径及可定位的贴装件数。

    Raises:
        ValueError: 输出位置无效或生成期间工程发生变化。
        OSError: 目标文件已经存在或无法创建。
    """
    output = output.resolve()
    # 写入验收输入目录会使报告自身改变版本指纹。
    inputs = (
        "production",
        "contracts",
        "firmware",
        "software",
        "enclosure",
        "simulation",
        "easyeda",
    )
    if output.suffix.lower() != ".html" or any(
        output.is_relative_to((project / folder).resolve()) for folder in inputs
    ):
        raise ValueError("请选择制造包和验收输入目录以外的新 HTML 文件。")
    if output.exists():
        raise FileExistsError(f"报告已存在 {output}")
    assessment, design = assessment_details(project)
    if not design:
        return assessment
    board = design.get("board") or {}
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
                if "board_mm" not in fp or fp["layer"] not in {"F.Cu", "B.Cu"}:
                    raise ValueError(f"{ref} 缺少可定位的板面坐标。")
                placements.append(
                    {
                        "ref": ref,
                        "code": code,
                        "mpn": offer.mpn,
                        "value": fp["value"],
                        "footprint": fp["footprint"],
                        "at": fp["board_mm"],
                        # 原生坐标已包含封装旋转，仅将原点换成板框左上角。
                        "pads": [
                            [
                                round(x - fp["at"][0] + fp["board_mm"][0], 6),
                                round(y - fp["at"][1] + fp["board_mm"][1], 6),
                            ]
                            for x, y in pads.get(ref, [])
                        ],
                        "side": fp["layer"],
                        "angle": fp["at"][2] if len(fp["at"]) > 2 else 0,
                    }
                )
    if design_revision(project) != assessment["revision"]:
        raise ValueError("报告生成期间工程已变化，请重新运行。")
    payload = {
        "name": design["product"],
        "assessment": assessment,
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
        "missing": assessment["missing"],
    }
