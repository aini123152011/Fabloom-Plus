"""把工程复验、跨端产物与可追溯的样板实测记录关联起来。"""

import json
import shutil
import tempfile
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from pydantic import AwareDatetime, Field, StrictFloat, model_validator

from .adapters.backend import kicad_erc
from .checks import check_schematic_layout, datasheet_inputs, easyeda_report, review_design
from .core import PRODUCT_INPUT_DIRS, Name, StrictModel, digest
from .production import verify_package
from .project import (
    fingerprints,
    product_at,
    publish_directory,
    write_json,
    writer,
)
from .simulation import simulate


class Criterion(StrictModel):
    """实测验收项目的闭区间。

    Attributes:
        description: 测试工况与测量方法。
        unit: 物理单位，定性项目使用 bool 并以 0、1 记录。
        minimum: 允许的最小值。
        maximum: 允许的最大值。
    """

    description: Name
    unit: Name
    minimum: float
    maximum: float

    @model_validator(mode="after")
    def limits(self) -> "Criterion":
        """校验测量边界。

        Returns:
            可用于判断实测结果的区间。

        Raises:
            ValueError: 下限大于上限或定性项目允许失败值。
        """
        if self.minimum > self.maximum or (
            self.unit == "bool" and (self.minimum, self.maximum) != (1, 1)
        ):
            raise ValueError("实测边界无效，定性项目需以 1 为通过值。")
        return self


class Qualification(StrictModel):
    """当前产品的验收范围。

    Attributes:
        circuits: 需逐一运行的仿真电路名。
        artifacts: 必须存在且纳入实测版本的工程相对路径。
        checks: 实测项目名到判据的映射。
    """

    circuits: list[Name] = []
    artifacts: list[Name] = []
    checks: dict[Name, Criterion] = Field(min_length=1)


class Trial(StrictModel):
    """一次独立样板测试的原始记录。

    Attributes:
        revision: 验收命令给出的工程版本指纹。
        lot: 样板批号。
        sample: 样品编号。
        operator: 实测人员。
        measured_at: 含时区的测量时间。
        conditions: 工况、测试接线和仪器说明。
        values: 对应验收计划中同名物理量的测量值。
        evidence: 相对记录所在目录的原始仪器日志、照片或测量表。
        review: 图面、协议、装配和未决事项的人工复核结论。
        approved: 人工复核是否通过，默认为待复核。
        previous: 复测时上一份记录的指纹。
        correction: 针对上一份记录的修正说明。
    """

    revision: str = Field(pattern="^[0-9a-f]{64}$")
    lot: Name
    sample: Name
    operator: Name
    measured_at: AwareDatetime
    conditions: Name
    values: dict[Name, StrictFloat] = Field(min_length=1)
    evidence: list[Name] = Field(min_length=1)
    review: Name
    approved: bool = Field(default=False, strict=True)
    previous: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    correction: Name | None = None


def local_file(root: Path, name: str) -> Path:
    """限定证据文件必须位于指定目录树内。

    Args:
        root: 产品或实测资料目录。
        name: 目录内的相对文件名。

    Returns:
        解析符号链接后的真实路径。

    Raises:
        ValueError: 使用绝对路径或越出指定目录。
    """
    target = (root / name).resolve()
    if Path(name).is_absolute() or not target.is_relative_to(root.resolve()):
        raise ValueError(f"证据路径超出目录 {name}")
    return target


def design_revision(project: Path) -> str:
    """计算硬件、契约、跨端源码、制造包和验收判据的统一指纹。

    Args:
        project: 产品目录。

    Returns:
        排除审查输出、运行缓存和界面状态的 SHA-256。
    """
    inputs = fingerprints(project) | datasheet_inputs(project)
    paths = [
        project / name
        for name in ("product.json", "spec.md", "sourcing.json", "qualification.json", "build.py")
    ]
    for folder in PRODUCT_INPUT_DIRS:
        base = project / folder
        for directory, children, files in base.walk():
            if folder in {"firmware", "software"}:
                # 仅从自动发现中剔除构建产物，验收计划显式列出的镜像仍参与指纹计算。
                children[:] = [
                    d
                    for d in children
                    if d not in {".pio", ".gradle", "build", "managed_components"}
                ]
                files = [
                    f
                    for f in files
                    if f != "local.properties"
                    and f not in {"sdkconfig.watch", "sdkconfig.watch.old"}
                ]
            paths.extend(directory / f for f in files)
    plan = project / "qualification.json"
    if plan.is_file():
        paths.extend(
            local_file(project, name)
            for name in Qualification.model_validate_json(plan.read_bytes()).artifacts
        )
    for path in paths:
        if (
            path.is_file()
            and "__pycache__" not in path.parts
            and path.name not in (".fabloom.lock", "wifi.json")
        ):
            inputs[path.resolve().relative_to(project.resolve()).as_posix()] = digest(path)
    return sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def prepare_trial(project: Path, output: Path) -> dict[str, Any]:
    """为当前版本生成待填实测记录、逐项判据和附件目录。

    Args:
        project: 含验收计划的产品目录。
        output: 尚不存在的独立目录，可放在产品的 audit 下。

    Returns:
        模板目录、版本指纹和待测项数量。仅表示模板生成成功。

    Raises:
        FileExistsError: 目标已存在，避免覆盖正在填写的测量记录。
        ValueError: 输出会污染设计版本、实测档案或生成时设计发生变化。
    """
    project = project.resolve()
    output = output.resolve()
    if output.is_relative_to(project) and (
        not output.is_relative_to(project / "audit")
        or output.is_relative_to(project / "audit/trials")
    ):
        raise ValueError("产品内的模板应置于 audit 下的独立目录，避开已封存的 trials。")
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with writer(project), tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        revision = design_revision(project)
        plan = Qualification.model_validate_json((project / "qualification.json").read_bytes())
        stage = Path(tmp) / "measurement"
        (stage / "files").mkdir(parents=True)
        # 测量值为空，防止尚未测量的项目被识别为真实的零读数。
        write_json(
            stage / "trial.json",
            {
                "revision": revision,
                "lot": "",
                "sample": "",
                "operator": "",
                "measured_at": None,
                "conditions": "",
                "values": dict.fromkeys(plan.checks),
                "evidence": [],
                "review": "",
                "approved": False,
            },
        )
        write_json(stage / "criteria.json", {"revision": revision, **plan.model_dump()})
        if design_revision(project) != revision:
            raise ValueError("生成模板期间工程发生变化。")
        publish_directory(stage, output)
    return {
        "status": "pass",
        "directory": str(output),
        "revision": revision,
        "count": len(plan.checks),
    }


def evaluate(plan: Qualification, trial: Trial) -> dict[str, Any]:
    """按产品验收边界重新判断每个实测项目。

    Args:
        plan: 经校验的实测项目及工况。
        trial: 实测记录。

    Returns:
        越界项、缺测项及人工复核状态。

    Raises:
        ValueError: 出现未知测量名或无效的定性测量值。
    """
    issues = []
    missing = sorted(plan.checks.keys() - trial.values.keys())
    for key, value in trial.values.items():
        if key not in plan.checks:
            raise ValueError(f"未知实测项目 {key}")
        rule = plan.checks[key]
        if rule.unit == "bool" and value not in (0, 1):
            raise ValueError(f"{key} 的定性实测值须为 0 或 1。")
        if not rule.minimum <= value <= rule.maximum:
            issues.append({"metric": key, "actual": value, **rule.model_dump()})
    status = (
        "fail"
        if issues
        else "missing"
        if missing
        else "pass"
        if trial.approved
        else "manual_review"
    )
    return {
        "status": status,
        "issues": issues,
        "missing": missing,
        "lot": trial.lot,
        "sample": trial.sample,
        "review": trial.review,
    }


def read_trials(project: Path) -> dict[str, Trial]:
    """复核已封存的测量记录、证据摘要和复测顺序。

    Args:
        project: 产品根目录。

    Returns:
        记录摘要与样板实测数据的映射。

    Raises:
        ValueError: 记录或附件被更改，复测链断开或时间倒序。
    """
    records = {}
    for folder in (project / "audit/trials").glob("?" * 64):
        path = folder / "record.json"
        if not path.is_file() or digest(path) != folder.name:
            raise ValueError(f"实测记录损坏 {folder.name}")
        payload = json.loads(path.read_bytes())
        trial = Trial.model_validate(payload["trial"])
        if set(payload["files"]) != set(trial.evidence):
            raise ValueError("实测附件清单不完整。")
        for name, expected in payload["files"].items():
            file = local_file(folder / "files", name)
            if not file.is_file() or digest(file) != expected:
                raise ValueError(f"原始实测证据缺失或改变 {name}")
        records[folder.name] = trial
    for trial in records.values():
        if trial.previous:
            prior = records.get(trial.previous)
            if not prior or prior.measured_at >= trial.measured_at or not trial.correction:
                raise ValueError("复测链缺少早期记录或修正说明。")
            if (prior.lot, prior.sample) != (trial.lot, trial.sample):
                raise ValueError("复测链引用了其他批次或样品。")
    return records


def record_trial(project: Path, report: Path) -> dict[str, Any]:
    """封存实测结果与原始附件，失败、缺项和复测均保留独立记录。

    Args:
        project: 含验收计划的产品工程。
        report: 实测 JSON 文件，附件相对该文件定位。

    Returns:
        实测判定与不可重复写入的记录编号。

    Raises:
        ValueError: 工程已过期、缺少证据、样品重复或未关联上次实测。
    """
    trial = Trial.model_validate_json(report.read_bytes())
    with writer(project):
        if trial.revision != design_revision(project) or trial.measured_at > datetime.now(UTC):
            raise ValueError("实测版本过期或测量时间晚于当前时间。")
        plan = Qualification.model_validate_json((project / "qualification.json").read_bytes())
        result = evaluate(plan, trial)
        parent = project / "audit/trials"
        parent.mkdir(parents=True, exist_ok=True)
        records = read_trials(project)
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            stage = Path(tmp) / "sample"
            files = {}
            for name in trial.evidence:
                source = local_file(report.parent, name)
                target = local_file(stage / "files", name)
                if (
                    not source.is_file()
                    or not source.stat().st_size
                    or source == report.resolve()
                    or target.exists()
                ):
                    raise ValueError(f"无效、空白或重复的实测附件 {name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                files[name] = digest(target)
            path = stage / "record.json"
            write_json(path, {"trial": trial.model_dump(mode="json"), "files": files})
            key = digest(path)
            if key in records:
                return {**result, "record": key}
            same = {
                k: t for k, t in records.items() if (t.lot, t.sample) == (trial.lot, trial.sample)
            }
            if same or trial.previous:
                previous = records.get(trial.previous or "")
                if (
                    not previous
                    or not trial.correction
                    or previous.measured_at >= trial.measured_at
                ):
                    raise ValueError("复测请填写上一记录编号、修正方法和后续实测时间。")
                if not same or trial.previous != max(same, key=lambda k: same[k].measured_at):
                    raise ValueError("复测须引用同一样品的最新记录。")
            if trial.revision != design_revision(project):
                raise ValueError("归档期间工程发生变化。")
            publish_directory(stage, parent / key)
    return {**result, "record": key}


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
        return {"status": "missing", "revision": revision, "missing": ["qualification.json"]}, {}
    plan = Qualification.model_validate_json(path.read_bytes())
    missing = []
    for name in plan.artifacts:
        artifact = local_file(project, name)
        if not artifact.is_file() or not artifact.stat().st_size:
            missing.append(name)
    for module in ("firmware", "enclosure", "software"):
        if module in product.modules and not any(
            name.startswith(module + "/") for name in plan.artifacts
        ):
            missing.append(f"{module} 模块的验收产物")
    if "simulation" in product.modules and not plan.circuits:
        missing.append("仿真电路")
    design, checks = review_design(project)
    if product.eda == "easyeda":
        checks["erc"] = (
            easyeda_report(project, "erc") if design["schematic"] else {"status": "missing"}
        )
    else:
        checks["erc"] = kicad_erc(project, product.name)
    schematic_layout = check_schematic_layout(project)
    checks["schematic_layout"] = schematic_layout
    missing.extend(schematic_layout.get("missing", []))
    if schematic_layout["status"] == "missing" and schematic_layout.get("reason"):
        missing.append(schematic_layout["reason"])
    checks["production"] = verify_package(project, project / "production", design)
    for circuit in plan.circuits:
        checks[f"simulation/{circuit}"] = simulate(project, circuit)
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
    # 仅当本版有实测且全部有效记录均已通过，签认才覆盖图面与契约的待核提示。
    reviewed_checks = []
    if states == {"pass"}:
        reviewed_checks = [
            key
            for key in ("contracts", "layout", "schematic_layout")
            if checks[key]["status"] == "manual_review"
        ]
    states.update(item["status"] for key, item in checks.items() if key not in reviewed_checks)
    state = "pass"
    if "fail" in states:
        state = "fail"
    elif missing or "missing" in states:
        state = "missing"
    elif "manual_review" in states:
        state = "manual_review"
    return {
        "status": state,
        "revision": revision,
        "checks": checks,
        "reviewed_checks": reviewed_checks,
        "missing": missing,
        "criteria": plan.model_dump()["checks"],
        "trials": active,
        "stale": stale,
    }, design
