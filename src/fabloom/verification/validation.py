"""核对跨端契约及原生网表、焊盘的一致性。"""

from pathlib import Path

from pydantic import ValidationError

from ..engineering.electrical import assignment_issues
from ..models import Mechanical
from ..models.delivery import ARTIFACT_CONTRACTS
from ..models.evidence import Report
from ..project import inspect_design
from ..rules.mechanical import check_mechanical
from .inputs import ReviewInputs, review_inputs


def validate_contracts(project: Path) -> dict[str, object]:
    """校验启用模块的契约，检查引脚、电平、安装孔与实际网表。

    Args:
        project: 产品工程目录。

    Returns:
        检查状态、缺失资料、违例和需要人工复核的协议项。
    """
    with review_inputs(project, routing=False) as inputs:
        # 显式复核已有原生设计时始终回读一次，即使可选契约只剩空模板。
        if inputs.context["files"]:
            _ = inputs.design
        return validate_inputs(inputs)


def validate_inputs(inputs: ReviewInputs, *, required: tuple[str, ...] | None = None) -> dict:
    """按启用模块核对契约，并保留其对应的电气证据。

    Args:
        inputs: 本轮工程上下文与按需读取的原生证据。
        required: 阶段必需契约名，省略时依据全部已启用模块确定。

    Returns:
        契约、引脚和机械检查结果。
    """
    contracts = inputs.contracts
    report = Report(citations={})
    if required is None:
        required = tuple(
            filename for module, filename in ARTIFACT_CONTRACTS.items() if module in inputs.modules
        )
    report.missing.extend(name for name in required if name not in contracts)
    if not contracts and not report.missing:
        report.missing.append("尚未定义跨端契约")
    # 仅将契约的字段错误归入本报告，原生文档异常由适配器保留原始诊断。
    try:
        spec = inputs.spec
        pins = inputs.pins if "pinmap.json" in contracts else None
        size = (
            Mechanical.model_validate(contracts["mechanical.json"])
            if "mechanical.json" in contracts
            else None
        )
    except ValidationError as exc:
        report.issues.extend(f"字段 {err['loc']} 格式无效 ({err['type']})" for err in exc.errors())
        return {
            "status": report.status,
            **report.model_dump(include={"issues", "missing", "manual_review"}),
        }
    detail = None
    if "constraints.json" in contracts and (spec.electrical or not spec.routing):
        detail = inputs.evaluate("electrical")
        report.issues.extend(detail["issues"])
        report.missing.extend(detail["missing"])
        report.manual_review.extend(detail["manual_review"])
    if pins is not None:
        if not pins:
            report.missing.append("pinmap.json 的 pins 为空")
        sheet = inputs.design["schematic"]
        if not sheet:
            report.missing.append("原理图")
        # 电气规则已对有网表的引脚做过分配检查。
        if not (spec.electrical and sheet):
            report.issues.extend(assignment_issues([pin.model_dump() for pin in pins], sheet))
    if size is not None:
        check_mechanical(size, inputs.design["board"], report)
    if "protocol.md" in contracts:
        if not any(
            line.strip() and not line.startswith("#")
            for line in contracts["protocol.md"].splitlines()
        ):
            report.missing.append("通信协议正文")
        else:
            report.manual_review.append("逐字段复核通信协议与两端实现。")
    result = report.model_dump(include={"issues", "missing", "manual_review"})
    if detail is not None:
        result["constraints"] = detail
    return {"status": report.status, **result}


def check_connectivity(project: Path) -> dict[str, object]:
    """逐引脚比较原理图 XML 网表和实际 PCB 焊盘。

    Args:
        project: 产品根目录。

    Returns:
        引脚数量、缺失焊盘、额外焊盘及网络不一致的明细。
    """
    return compare_connectivity(inspect_design(project))


def compare_connectivity(data: dict) -> dict:
    """对比一次回读中的逻辑引脚和物理焊盘。

    Args:
        data: 含原理图及板文件的原生回读。

    Returns:
        连接数量和逐脚差异。
    """
    sheet, board = data["schematic"], data["board"]
    if not sheet or not board or not sheet["nets"]:
        return {"status": "missing", "reason": "需要原理图网表和 PCB 文件。"}
    if "verification" in sheet:
        for check in (sheet["verification"], board.get("verification")):
            if not check:
                return {"status": "missing", "reason": "专业版 PCB 缺少焊盘核验记录。"}
            if check["status"] == "missing":
                return check
        problems = (
            sheet["verification"]["issues"]
            + sheet.get("instances", [])
            + board["verification"]["issues"]
        )
        return {
            "status": "fail" if problems else "pass",
            "pins": sheet["verification"]["pins"],
            "pads": board["verification"]["pads"],
            "differences": problems,
        }
    pins = {pin: net for net, members in sheet["nets"].items() for pin in members}
    pads = board["pads"]
    differences = [
        {"pin": key, "schematic": pins.get(key), "board": pads.get(key)}
        for key in sorted(pins.keys() | pads.keys())
        if pins.get(key) != pads.get(key)
    ]
    return {
        "status": "fail" if differences else "pass",
        "pins": len(pins),
        "pads": len(pads),
        "differences": differences,
    }
