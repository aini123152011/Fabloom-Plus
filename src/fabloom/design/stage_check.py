"""按当前任务或指定阶段执行只读自检，保留每项原始证据和人工判据。"""

from collections.abc import Callable
from functools import partial
from pathlib import Path
from xml.etree.ElementTree import ParseError

from pydantic import ValidationError

from ..acceptance import assess_product
from ..core import combined_status
from ..core.errors import validation_error
from ..core.storage import local_file
from ..engineering.simulation import simulate
from ..manufacturing import verify_release
from ..models import Mechanical
from ..models.delivery import ARTIFACT_CONTRACTS
from ..models.evidence import Report
from ..models.qualification import Qualification
from ..project import product_at
from ..project.scope import active_modules
from ..project.tasks import State
from ..rules.constraints import Scope
from ..rules.mechanical import check_mechanical
from ..sourcing import estimate_cost
from ..verification import check_schematic_layout, verified_images
from ..verification.inputs import ReviewInputs, review_inputs
from ..verification.layout import evaluate_layout
from ..verification.validation import compare_connectivity, validate_inputs
from .brainstorm import feasibility
from .knowledge import guidance
from .stages import STAGES, resolve_stage, stage_contracts

_ACTIONS = {
    "task": "核对前置任务、阻塞条件和失效证据，复验后更新交接记录。",
    "feasibility": "补齐方案问题和约束，核对已选路线的工程余量。",
    "contracts": "按缺项和冲突修订契约，用当前网表和板框复核。",
    "electrical": "核对手册引文、电气工况、引脚复用和供电余量。",
    "routing": "核对布线预算、参考面和实填铜。",
    "mechanical": "对照原生板框核对安装孔、开口定位、层叠与钢网。",
    "erc": "保存原理图后核对原生 ERC 明细，嘉立创工程需更新原生报告。",
    "schematic_layout": "逐页核对标题栏、分区、文字和电源方向。",
    "netlist": "从嘉立创重新导出 ENET，核对独立清单与原生实例。",
    "connectivity": "核对原理图端点与实际焊盘的逐脚网络。",
    "layout": "核对原生 DRC、去耦、晶振与布线检查，逐面检查板图。",
    "visual": "用 render 导出缺失或过期的整图，逐页逐面查看并记录人工结论。",
    "cost": "用 cost 核对本批预算、缺料和缺价，按需用 refresh-prices --online 复询。",
    "production": "核对 production 中的制造包、BOM、坐标、钢网与采购条件。",
    "assessment": "按 assess 中的判据补齐当前版本交付件、人工复核和实测记录。",
    "simulation": "核对 qualification.json 的 circuits、Ngspice 和对应测量边界。",
    "artifacts": "核对 qualification.json 中本模块的交付文件与实际实现。",
}


def _run(operation: Callable[[], dict]) -> dict:
    """保留单项错误，使独立的后续检查仍可执行。

    Args:
        operation: 不写入产品状态的检查。

    Returns:
        原始检查报告或结构化错误。
    """
    try:
        return operation()
    except ValidationError as exc:
        return validation_error(exc)
    except (ValueError, OSError, ParseError) as exc:
        return {"status": "error", "reason": str(exc)}


def _visual(project: Path, sides: list[str]) -> dict:
    """仅认可与本版对应的整图，图面内容交由人工复核。

    Args:
        project: 产品根目录。
        sides: 当前阶段实际需要的图面。

    Returns:
        图片相对路径、过期诊断与待补图面。
    """
    images = {}
    warnings = []
    missing = []
    for side in sides:
        verified, skipped = verified_images(project, whole_side=side)
        images[side] = [name for _, name, _ in verified]
        warnings.extend(skipped)
        if not verified or skipped:
            missing.append(side)
    return {
        "status": "missing" if missing else "manual_review",
        "images": images,
        "missing": missing,
        "warnings": warnings,
    }


def _module_evidence(project: Path, key: str) -> dict:
    """只复验本阶段登记的电路或交付件。

    Args:
        project: 产品目录。
        key: 仿真、固件、外壳或配套软件阶段。

    Returns:
        各电路运行结果或模块交付件的存在性和待核状态。
    """
    path = project / "qualification.json"
    if not path.is_file():
        return {"status": "missing", "missing": ["qualification.json"]}
    plan = Qualification.model_validate_json(path.read_bytes())
    if key == "simulation":
        if not plan.circuits:
            return {"status": "missing", "missing": ["qualification.json 的 circuits"]}
        circuits = {
            name: _run(partial(simulate, project, name)) for name in dict.fromkeys(plan.circuits)
        }
        return {"status": _status(circuits), "circuits": circuits}
    names = [name for name in plan.artifacts if name.startswith(key + "/")]
    missing = []
    for name in names:
        file = local_file(project, name)
        if (
            not file.is_relative_to(project.resolve() / key)
            or not file.is_file()
            or not file.stat().st_size
        ):
            missing.append(name)
    if not names:
        missing.append(f"{key} 模块的验收产物")
    return {"status": "missing" if missing else "manual_review", "files": names, "missing": missing}


def _netlist(inputs: ReviewInputs) -> dict:
    """核对专业版制造网表与原理图实例。

    Args:
        inputs: 当前阶段的原生回读。

    Returns:
        清单核验结果和页内实例差异。
    """
    sheet = inputs.design["schematic"]
    if not sheet:
        return {"status": "missing", "reason": "缺少专业版网表或清单。"}
    issues = sheet.get("instances", [])
    result = sheet["verification"]
    return {**result, "instances": issues, "status": "fail" if issues else result["status"]}


def _mechanical(inputs: ReviewInputs) -> dict:
    """在 PCB 阶段单独核对已声明的机械契约。

    Args:
        inputs: 共享的原生板图与契约。

    Returns:
        板框、层叠、孔位和锚点诊断。
    """
    report = Report(citations={})
    size = Mechanical.model_validate(inputs.contracts["mechanical.json"])
    check_mechanical(size, inputs.design["board"], report)
    return {
        "status": report.status,
        **report.model_dump(include={"issues", "missing", "manual_review"}),
    }


def _engineering(inputs: ReviewInputs, key: str, checks: dict) -> None:
    """复用同一份回读执行所选的契约、电气、原理图与板级检查。

    Args:
        inputs: 本轮冻结的工程输入。
        key: 标准阶段名。
        checks: 按检查名保存原始判据和诊断。
    """
    project = inputs.project
    if key in ("electrical", "emc"):
        scope: Scope = "electrical" if key == "electrical" else "routing"
        checks[scope] = _run(lambda: inputs.evaluate(scope))
        return
    if key in ("design", "contracts", "review"):
        checks["contracts"] = _run(lambda: validate_inputs(inputs))
    elif key == "pinmux" or key in ARTIFACT_CONTRACTS:
        checks["contracts"] = _run(lambda: validate_inputs(inputs, required=STAGES[key].required))
    elif key == "schematic" and (
        "pinmap.json" in inputs.contracts or "constraints.json" in inputs.contracts
    ):
        checks["contracts"] = _run(lambda: validate_inputs(inputs, required=()))
    sides = []
    if key in ("schematic", "review"):
        checks["erc"] = _run(lambda: inputs.backend.check("erc", inputs.context["files"]))
        checks["schematic_layout"] = _run(lambda: check_schematic_layout(project))
        if inputs.context["product"]["eda"] == "easyeda":
            checks["netlist"] = _run(lambda: _netlist(inputs))
        sides.append("schematic")
    if key in ("pcb", "review"):
        checks["connectivity"] = _run(lambda: compare_connectivity(inputs.design))
        checks["layout"] = _run(lambda: evaluate_layout(inputs))
        if key == "pcb" and "mechanical.json" in inputs.contracts:
            checks["mechanical"] = _run(lambda: _mechanical(inputs))
        sides.extend(["front", "back"])
        if "error" not in (checks["connectivity"]["status"], checks["layout"]["status"]):
            layers = (inputs.design["board"] or {}).get("copper_layers", [])
            if len(layers) == 4:
                sides.extend(["inner1", "inner2"])
    if sides:
        checks["visual"] = _run(lambda: _visual(project, sides))


def _status(checks: dict) -> str:
    """保留执行错误、硬冲突、缺项和人工复核的独立状态。

    Args:
        checks: 本阶段的原始报告。

    Returns:
        按 CLI 退出语义合并的结果。
    """
    states = {report["status"] for report in checks.values()}
    return combined_status(states)


def lesson_checks(checks: dict) -> dict[str, dict]:
    """列出能按原对象复验的子检查，保留独立的 DRC 与走线判定。

    Args:
        checks: 阶段自检原始结果。

    Returns:
        用于采集和验证的稳定检查名与结果。
    """
    allowed = {
        "contracts",
        "electrical",
        "routing",
        "mechanical",
        "erc",
        "netlist",
        "schematic_layout",
        "connectivity",
        "cost",
    }
    reports = {k: v for k, v in checks.items() if k in allowed}
    layout = checks.get("layout", {})
    for name in ("drc", "tracks"):
        if name in layout:
            reports[f"layout.{name}"] = layout[name]
    return reports


def stage_check(
    project: Path,
    task: str | None = None,
    stage: str | None = None,
    quantity: int = 5,
    only: list[str] | None = None,
) -> dict:
    """按 --task 或 --stage 执行阶段自检，采购阶段可用 --quantity 指定板数。

    Args:
        project: 产品根目录。
        task: 任务编号，提供时复核依赖和已登记证据。
        stage: 本轮阶段，默认使用任务记录。
        quantity: 本轮采购板数，默认 5 块。
        only: 本轮允许的模块，省略时沿用产品配置。

    Returns:
        原始判据、汇总状态和未通过项的后续操作。

    Raises:
        ValueError: 任务、阶段或输入版本无效。
    """
    product = product_at(project)
    selected = active_modules(product, only)
    key, record, rows = resolve_stage(
        project, task, stage, enabled=product.modules, selected=selected
    )
    checks: dict[str, dict] = {}
    if record:
        row = rows[record.id]
        stale = {
            name: item["stale_evidence"] for name, item in rows.items() if item["stale_evidence"]
        }
        blocked = row["status"] == State.BLOCKED or row["waiting_for"] or stale
        checks["task"] = {
            "status": "missing" if blocked else "pass",
            "waiting_for": row["waiting_for"],
            "stale_evidence": stale,
            "next_step": row["next_step"],
        }
    if key == "brainstorm":
        if record and (project / "tasks" / record.id / "proposal.json").is_file():
            checks["feasibility"] = _run(lambda: feasibility(project, record.id))
        else:
            checks["feasibility"] = {
                "status": "missing",
                "reason": "请用 --task 指定含 proposal.json 的探索任务。",
            }
    elif key == "sourcing":
        checks["cost"] = _run(lambda: estimate_cost(project, quantity=quantity))
    elif key == "manufacturing":
        checks["production"] = _run(lambda: verify_release(project, project / "production"))
    elif key == "acceptance":
        checks["assessment"] = _run(lambda: assess_product(project))
    elif key == "simulation":
        checks["simulation"] = _run(lambda: _module_evidence(project, key))
    else:
        names = stage_contracts(key, product.eda)
        with review_inputs(
            project,
            routing=key in ("pcb", "emc", "review"),
            contract_names=names,
            selected=selected,
        ) as inputs:
            _engineering(inputs, key, checks)
        if key in ARTIFACT_CONTRACTS:
            checks["artifacts"] = _run(lambda: _module_evidence(project, key))
    return {
        "stage": key,
        "active_modules": selected,
        "task": task,
        **guidance(project, {key, *STAGES[key].rules}, set(record.scope) if record else set()),
        "lesson_candidates": [
            name for name, item in lesson_checks(checks).items() if item["status"] == "fail"
        ],
        "failed_trials": [
            record
            for record, trial in checks.get("assessment", {}).get("trials", {}).items()
            if trial["status"] == "fail"
        ],
        "status": _status(checks),
        "checks": checks,
        "next_steps": {
            name: _ACTIONS[name] for name, check in checks.items() if check["status"] != "pass"
        },
    }
