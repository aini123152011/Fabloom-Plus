"""按检查范围执行电气与布线规则，复用本轮已验证的手册证据。"""

from typing import Any, Literal

from ..engineering.electrical import check_electrical
from ..engineering.routing import check_routing
from ..models import Constraints, Pin
from ..models.evidence import Report

Scope = Literal["all", "electrical", "routing"]


def evaluate_constraints(
    spec: Constraints, pins: list[Pin], design: dict, scope: Scope, evidence: Report
) -> dict[str, Any]:
    """在同一次原生回读上完成参数追溯和约束检查。

    Args:
        spec: 已校验的工程约束。
        pins: 本轮核验使用的引脚契约。
        design: 保存后回读的原理图和板数据。
        scope: all、electrical 或 routing。
        evidence: 本轮手册核验结果，各检查范围独立记录诊断。

    Returns:
        按证据编号可追溯的模型结果、诊断和综合状态。
    """
    sheet = design.get("schematic")
    report = evidence.model_copy(deep=True)
    if scope != "routing" and spec.electrical and sheet:
        check_electrical(spec.electrical, [pin.model_dump() for pin in pins], sheet, report)
    if scope != "electrical" and spec.routing:
        if board := design.get("board"):
            check_routing(spec.routing, board, report)
        else:
            report.missing.append("板级约束需要原生 PCB。")
    if not any(
        section and any(section.model_dump().values())
        for name, section in (("electrical", spec.electrical), ("routing", spec.routing))
        if scope in ("all", name)
    ):
        report.missing.append(f"{scope} 范围缺少可执行约束。")
    return {
        "status": report.status,
        **report.model_dump(mode="json"),
        "documents": spec.model_dump()["documents"],
        "files": design.get("files", {}),
    }
