"""汇总原生检查、板级几何和已声明布线约束。"""

from pathlib import Path

from ..core import combined_status
from ..models.geometry import capabilities
from ..rules.pcb import bypass_distances, check_tracks, crystal_via_checks
from .inputs import ReviewInputs, review_inputs

_MISSING_LAYOUT = "原生 DRC 一致性检查需要同名原理图和 PCB。"


def check_layout(project: Path) -> dict[str, object]:
    """运行原生 DRC、原理图一致性、布线方向、线宽和晶振过孔规则。

    Args:
        project: 含原理图和板文件的产品根目录。

    Returns:
        原生检查、晶振网络判断、视觉复核状态及综合结果。
    """
    with review_inputs(project) as inputs:
        if not inputs.backend.has_document(True) or not inputs.backend.has_document(False):
            return {"status": "missing", "reason": _MISSING_LAYOUT}
        return evaluate_layout(inputs)


def evaluate_layout(inputs: ReviewInputs) -> dict:
    """对本轮板数据执行原生 DRC 和板级规则。

    Args:
        inputs: 本轮设计、契约和手册证据。

    Returns:
        原生检查与工程规则明细。
    """
    design = inputs.design
    if not design["schematic"] or not design["board"]:
        return {"status": "missing", "reason": _MISSING_LAYOUT}

    board = design["board"]
    pins = inputs.pins
    crystal = crystal_via_checks(design, pins)
    bypass = bypass_distances(board, pins)
    native = inputs.backend.check("drc", design["files"])
    result: dict[str, object] = {
        "drc": native,
        "bypass": bypass,
        "crystal": crystal,
        "scope": "declared" if pins else "missing",
        "visual": "manual_review",
    }
    statuses = {row["status"] for row in crystal + bypass} | {native["status"], "manual_review"}
    if capabilities(board).tracks_mm:
        tracks = check_tracks(board, pins)
        statuses.add(tracks["status"])
        result["tracks"] = tracks
    else:
        issues = board.get("geometry_issues", {})
        reason = issues.get("layers") or issues.get("tracks_mm", "")
        result["manual_review"] = [f"{reason}请在原生编辑器核对线宽、转角、叠层、回流路径与丝印。"]
    if inputs.spec.routing:
        detail = inputs.evaluate("routing")
        statuses.add(detail["status"])
        result["constraints"] = detail
    if not pins and ("pinmap.json" in inputs.contracts or "firmware" in inputs.modules):
        statuses.add("missing")
        result["missing"] = ["pinmap.json 的 pins 为空或缺失。"]
    return {"status": combined_status(statuses), **result}
