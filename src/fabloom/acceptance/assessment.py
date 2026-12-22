"""汇总同版工程复验、制造资料、样板记录和签认范围。"""

from pathlib import Path
from typing import Any

from ..core import combined_status
from ..core.storage import local_file
from ..engineering.simulation import simulate_circuit
from ..manufacturing import verify_package
from ..models.delivery import ARTIFACT_CONTRACTS
from ..models.qualification import Qualification
from ..project import product_at
from ..project.revision import design_revision
from ..verification.native import erc
from ..verification.review import review_design
from ..verification.schematic import check_schematic_layout
from .trials import evaluate, read_trials


def assess_product(project: Path) -> dict[str, Any]:
    """复验原理图版面、电气与板级设计、仿真、制造包、跨端产物和样板实测记录。

    Args:
        project: 含产品定义、验收计划和工程证据的目录。

    Returns:
        各项原始检查结果、本版签认覆盖的待核项、待测项目、过期记录和样品级结论。
    """
    return assessment_details(project)[0]


def assessment_details(project: Path) -> tuple[dict[str, Any], dict]:
    """回读一次工程并将本次验收结果与原生坐标一并交给报告生成器。

    Args:
        project: 待验收工程目录。

    Returns:
        验收报告和同版本原生设计，缺少验收计划时设计为空。
    """
    revision = design_revision(project)
    product = product_at(project)
    path = project / "qualification.json"
    if not path.is_file():
        return {
            "status": "missing",
            "revision": revision,
            "modules": product.modules,
            "missing": ["qualification.json"],
        }, {}
    plan = Qualification.model_validate_json(path.read_bytes()).for_modules(product.modules)
    missing = []
    if not plan.checks:
        missing.append("当前启用模块的实测判据")
    for name in plan.artifacts:
        artifact = local_file(project, name)
        if not artifact.is_file() or not artifact.stat().st_size:
            missing.append(name)
    for module in ARTIFACT_CONTRACTS:
        if module in product.modules and not any(
            name.startswith(module + "/") for name in plan.artifacts
        ):
            missing.append(f"{module} 模块的验收产物")
    if "simulation" in product.modules and not plan.circuits:
        missing.append("仿真电路")
    design, checks = review_design(project)
    checks["erc"] = erc(project) if design["schematic"] else {"status": "missing"}
    schematic_layout = check_schematic_layout(project)
    checks["schematic_layout"] = schematic_layout
    missing.extend(schematic_layout.get("missing", []))
    if schematic_layout["status"] == "missing" and schematic_layout.get("reason"):
        missing.append(schematic_layout["reason"])
    checks["production"] = verify_package(project, project / "production", design)
    # 实物签认仅覆盖工艺待核项，不能替代成本契约中缺失的报价。
    if cost := checks["production"].get("cost"):
        if cost["status"] == "missing":
            missing.extend(cost["missing"])
    for circuit in plan.circuits:
        checks[f"simulation/{circuit}"] = simulate_circuit(project, circuit, design["schematic"])
    for stage in ("contracts", "layout"):
        if detail := checks[stage].get("constraints"):
            checks[f"constraints/{stage}"] = {"status": detail["status"]}
    records = read_trials(project)
    replaced = {t.previous for t in records.values() if t.previous}
    active = {
        k: evaluate(plan, t)
        for k, t in records.items()
        if t.revision == revision and k not in replaced
    }
    stale = [k for k, t in records.items() if t.revision != revision]
    if not active:
        missing.append("当前版本样板实测和人工复核记录")
    if design_revision(project) != revision:
        raise ValueError("验收期间工程已变化，请重新运行。")
    states = {trial["status"] for trial in active.values()}

    reviewed_checks = []
    if states == {"pass"}:
        # 约束还单独记录诊断，只有已通过自动复验的制造包可签认工艺项。
        eligible = ["contracts", "layout", "schematic_layout"]
        if checks["production"].get("data_status") == "pass":
            eligible.append("production")
        reviewed_checks = [key for key in eligible if checks[key]["status"] == "manual_review"]
    states.update(item["status"] for key, item in checks.items() if key not in reviewed_checks)
    if missing:
        states.add("missing")
    return {
        "status": combined_status(states),
        "revision": revision,
        "modules": product.modules,
        "checks": checks,
        "reviewed_checks": reviewed_checks,
        "missing": missing,
        "criteria": plan.model_dump(exclude_none=True)["checks"],
        "trials": active,
        "stale": stale,
    }, design
