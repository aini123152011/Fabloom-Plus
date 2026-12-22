"""创建测量模板，封存样板实测、附件和复测记录。"""

import json
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import AwareDatetime, Field, StrictFloat

from ..core import Name, StrictModel, digest
from ..core.storage import local_file, publish_directory, write_json, writer
from ..models.qualification import Qualification
from ..project.context import product_at
from ..project.revision import design_revision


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


def trial_plan(project: Path) -> Qualification:
    """读取已启用模块的实测判据，兼容独立测量目录。

    Args:
        project: 产品或独立测量目录。

    Returns:
        当前版本的实测计划。

    Raises:
        ValueError: 缺少适用于本版的实测判据。
    """
    plan = Qualification.model_validate_json((project / "qualification.json").read_bytes())
    if (project / "product.json").is_file():
        plan = plan.for_modules(product_at(project).modules)
    if not plan.checks:
        raise ValueError("请在 qualification.json 补充当前启用模块的实测判据。")
    return plan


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
        plan = trial_plan(project)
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
        write_json(
            stage / "criteria.json", {"revision": revision, **plan.model_dump(exclude_none=True)}
        )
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
        plan = trial_plan(project)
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
