"""从真实检查、原生换料和样板实测中采集问题，复验后发布人工建议。"""

from contextlib import nullcontext
from pathlib import Path
from typing import Annotated

import typer

from ..acceptance.trials import evaluate, read_trials, trial_plan
from ..core import combined_status, digest
from ..core.storage import writer
from ..project import design_revision, fingerprints, product_at
from ..project.history import snapshot_diff
from ..sourcing import estimate_cost
from ..sourcing.budget import CostPlan
from ..verification.validation import compare_connectivity
from ..workspace.library import library_root
from .impact import replacements
from .knowledge import (
    Evidence,
    Lesson,
    Source,
    Verification,
    publish_advice,
    read_lesson,
    save_lesson,
)
from .stage_check import lesson_checks, stage_check
from .stages import resolve_stage


def _trial(project: Path, source: Source, revision: str, capture: bool) -> tuple[dict, dict]:
    """从失败样品沿同一复测链选择最新记录，复核原始附件与判据。

    Args:
        project: 产品根目录。
        source: 首次失败的记录索引。
        revision: 本轮设计指纹。
        capture: 初次采集时读取指定失败项，复验时跟踪后续记录。

    Returns:
        带记录编号和实测值的判定、对应验收判据。

    Raises:
        ValueError: 记录不存在、复测分叉或版本不符。
    """
    records = read_trials(project)
    key = source.trial or ""
    if key not in records:
        raise ValueError("找不到指定的实测记录。")
    if not capture:
        while children := [k for k, row in records.items() if row.previous == key]:
            if len(children) != 1:
                raise ValueError("同一样品存在多条复测分支，请核实记录。")
            key = children[0]
    trial = records[key]
    if trial.revision != revision:
        raise ValueError("实测记录与当前工程版本不符，请按原记录链复测。")
    plan = trial_plan(project)
    result = evaluate(plan, trial)
    result.update(record=key, values=trial.values, correction=trial.correction)
    return result, plan.model_dump(mode="json", exclude_none=True)["checks"]


def _cost_criteria(project: Path, report: dict) -> dict:
    """固定批量、预算、模块归属和装用位号，允许实际价格、料号和费用改变。

    Args:
        project: 产品根目录。
        report: 单批采购核算明细。

    Returns:
        复验时需要逐项匹配的采购条件。
    """
    plan = CostPlan.load(project, report["currency"])
    batch = plan.batches.get(report["quantity"])
    return {
        "currency": plan.currency,
        "quantity": report["quantity"],
        "bom_per_board": plan.bom_per_board,
        "self_assembly": plan.self_assembly,
        "loss_percent": plan.loss_percent,
        "modules": plan.modules,
        "limit": batch.limit if batch else None,
        "extras": sorted(batch.extras) if batch else [],
        "refs": sorted(ref for line in report["lines"] for ref in line["refs"]),
    }


def _replacement(project: Path, source: Source) -> tuple[dict, dict]:
    """核对同位号真实换料、当前报价映射和原生连接。

    Args:
        project: 产品目录。
        source: 带快照和位号的采购记录。

    Returns:
        采购与连通性报告，以及要保持不变的器件前后值。

    Raises:
        ValueError: 快照无换料、单纯增删位号或无法识别新旧型号。
    """
    snapshot = source.snapshot or ""
    changes, _, design = snapshot_diff(project, snapshot)
    change = replacements(changes).get(source.ref or "")
    if not change:
        raise ValueError("快照与当前网表缺少同一位号的型号或采购编号变更。")
    criteria = {"change": change}
    cost = estimate_cost(project, quantity=source.quantity)
    connectivity = compare_connectivity(design)
    lines = [line for line in cost.get("lines", []) if source.ref in line["refs"]]
    status = combined_status(
        {cost["status"], connectivity["status"], "pass" if lines else "missing"}
    )
    return {"status": status, "cost": cost, "connectivity": connectivity, "offers": lines}, criteria


def _check(project: Path, source: Source) -> tuple[dict, dict]:
    """只选取原阶段中有明确判定的子项，避免用其他通过项替代。

    Args:
        project: 产品目录。
        source: 首次问题的检查名、阶段和批量。

    Returns:
        对应子项与可比较的输入条件。

    Raises:
        ValueError: 阶段不适用、检查缺失或原生报告不完整。
    """
    checks = stage_check(project, stage=source.stage, quantity=source.quantity)["checks"]
    reports = lesson_checks(checks)
    if source.check not in reports:
        raise ValueError(f"当前阶段缺少 {source.check} 检查，请核实输入与阶段。")
    result = reports[source.check]
    if result["status"] in {"error", "missing"}:
        raise ValueError(
            f"{source.check} 缺少有效证据，{result.get('reason') or result.get('missing') or '请重跑阶段自检。'}"
        )
    if source.check == "cost":
        return result, _cost_criteria(project, result)
    criteria: dict[str, str | dict[str, str]] = {}
    if source.check in {"layout.drc", "erc"}:
        criteria["rules"] = {
            k: v
            for k, v in fingerprints(project).items()
            if k.endswith((".kicad_pro", ".kicad_dru", ".ecfg"))
        }
    if source.check in {"layout.tracks", "mechanical", "electrical", "routing", "contracts"}:
        names = {"layout.tracks": ["pinmap"], "mechanical": ["mechanical"]}.get(
            source.check, ["constraints", "pinmap", "mechanical"]
        )
        for name in names:
            path = project / f"contracts/{name}.json"
            if path.is_file():
                criteria[name] = digest(path)
    return result, criteria


def _observe(project: Path, source: Source, *, capture: bool = False) -> Evidence:
    """在同一工程版本内采集事实，拒绝检查期间变化的输入。

    Args:
        project: 产品根目录。
        source: 指定的原生、采购或实测来源。
        capture: 初次采集为真，默认执行复验。

    Returns:
        含版本、判据和原始结果的 JSON 兼容证据。

    Raises:
        ValueError: 检查期间设计或专业版报告改变。
    """
    revision = design_revision(project)
    files = {}
    if source.snapshot:
        name = f"audit/snapshots/{source.snapshot}/design.json"
        files[name] = digest(project / name)
    if source.check in {"layout.drc", "erc"}:
        if source.eda == "easyeda":
            files["audit/easyeda.json"] = digest(project / "audit/easyeda.json")
        files.update(
            {
                k: v
                for k, v in fingerprints(project).items()
                if k.endswith((".kicad_sch", ".kicad_pcb", ".esch2", ".epcb2", ".enet", ".epro2"))
            }
        )
    if source.check == "trial":
        result, criteria = _trial(project, source, revision, capture)
    elif source.check == "replacement":
        result, criteria = _replacement(project, source)
    else:
        result, criteria = _check(project, source)
    if revision != design_revision(project) or any(
        digest(project / k) != v for k, v in files.items()
    ):
        raise ValueError("采集期间工程或检查报告已变化，请重试。")
    data = Evidence(revision=revision, result=result, criteria=criteria, files=files)
    return Evidence.model_validate_json(data.model_dump_json())


def capture_lesson(
    project: Path,
    stage: str | None = None,
    task: str | None = None,
    check: str | None = None,
    scope: str | None = None,
    quantity: int = 5,
    snapshot: str | None = None,
    ref: str | None = None,
    trial: str | None = None,
) -> dict:
    """采集阶段失败项、--snapshot 与 --ref 对应的换料，或 --trial 实测越界记录。

    Args:
        project: 产品根目录。
        stage: 标准阶段，省略时采用任务阶段或由来源推断。
        task: 关联任务编号。
        check: 阶段自检返回的可采集检查名，如 layout.drc。
        scope: 适用标签，默认沿用任务的唯一范围或 all。
        quantity: 采购批量，单位为块。
        snapshot: 换料前的原生快照编号。
        ref: 同一快照中已替换的位号。
        trial: 已封存的失败实测编号。

    Returns:
        可重复引用的工程复盘编号及采集证据。

    Raises:
        ValueError: 来源冲突、没有确认失败、目标不明确或证据过期。
    """
    project = project.resolve()
    with writer(project, hardware=False):
        product = product_at(project)
        special = (
            "acceptance" if trial is not None else "sourcing" if snapshot is not None else None
        )
        if (
            (snapshot is None) != (ref is None)
            or (trial is not None and snapshot is not None)
            or (special and check is not None)
        ):
            raise ValueError("请单独指定阶段检查、换料快照与位号，或实测记录。")
        key, record, _ = resolve_stage(
            project, task, stage or special, enabled=product.modules, selected=product.modules
        )
        if special and special != key:
            raise ValueError(f"该来源的适用阶段为 {special}。")
        if scope is None and record and record.scope:
            if len(record.scope) > 1:
                raise ValueError("任务涉及多个范围，请用 --scope 指明经验适用范围。")
            scope = record.scope[0]
        if special:
            check = "trial" if trial is not None else "replacement"
        elif check in {"trial", "replacement"}:
            raise ValueError("实测需提供 --trial，换料需提供 --snapshot 和 --ref。")
        else:
            check = check or {
                "pcb": "layout.drc",
                "schematic": "erc",
                "sourcing": "cost",
                "electrical": "electrical",
                "emc": "routing",
                "contracts": "contracts",
            }.get(key)
        if not check:
            raise ValueError("请用 --check 指定阶段自检的 lesson_candidates 中的一项。")
        source = Source(
            product=product.name,
            eda=product.eda,
            task=task,
            stage=key,
            scope=scope or "all",
            check=check,
            quantity=quantity,
            snapshot=snapshot,
            ref=ref,
            trial=trial,
        )
        before = _observe(project, source, capture=True)
        if source.check != "replacement" and before.result["status"] != "fail":
            raise ValueError("只有确认失败的检查才能采集为问题。")
        item = save_lesson(project, Lesson(source=source, before=before))
        return {"status": "pass", "id": item.id, **item.model_dump(mode="json")}


def _recheck(project: Path, item: Lesson) -> Evidence:
    """按原检查条件复验，拒绝删除判据或变更检查对象。

    Args:
        project: 产品根目录。
        item: 已核对的原始档案。

    Returns:
        当前版本的复验结果。

    Raises:
        ValueError: 判据不一致或未发生实际修正。
    """
    after = _observe(project, item.source)
    if after.criteria != item.before.criteria or (
        item.source.snapshot and after.files != item.before.files
    ):
        raise ValueError("复验对象或原判据已改变，请核对预算、位号、契约和实测边界。")
    if after.result["status"] == "pass" and item.source.check in {"layout.drc", "erc"}:
        files = {
            k for k in after.files.keys() | item.before.files.keys() if k.startswith("hardware/")
        }
        if all(after.files.get(k) == item.before.files.get(k) for k in files):
            raise ValueError("原生设计与首次失败时相同，请核实实际修正和原生报告。")
    return after


def verify_lesson(
    project: Path,
    lesson_id: str,
    cause: Annotated[str, typer.Option()],
    fix: Annotated[str, typer.Option()],
) -> dict:
    """用同一检查复验实际修正，--cause 记录根因，--fix 记录已执行的动作。

    Args:
        project: 产品根目录。
        lesson_id: 原始复盘编号。
        cause: 经核对的根因。
        fix: 已实施的修正。

    Returns:
        复验判定和证据，只有通过项写入档案。
    """
    project = project.resolve()
    with writer(project, hardware=False):
        item = read_lesson(project, lesson_id)
        after = _recheck(project, item)
        status = after.result["status"]
        if status == "pass":
            verification = Verification(cause=cause, fix=fix, after=after)
            save_lesson(project, item.model_copy(update={"verification": verification}), item)
        return {"id": lesson_id, "status": status, "after": after.model_dump(mode="json")}


def promote_lesson(
    project: Path,
    lesson_id: str,
    advice: Annotated[str, typer.Option()],
    workspace: Path | None = None,
) -> dict:
    """重新核实复验依据，用 --advice 发布可跨工程复用的人工复核建议。

    Args:
        project: 产品根目录。
        lesson_id: 通过复验的编号。
        advice: 对后续工程适用的核对方法与条件。
        workspace: 默认最近工作区，首次共享可指定包含产品的目录。

    Returns:
        建议编号、来源和工作区记录位置。

    Raises:
        ValueError: 工作区未定位、证据过期、复验失效或同号冲突。
    """
    project = project.resolve()
    root = library_root(project, workspace)
    if root is None:
        raise ValueError("请用 --workspace 指定本产品所在的工作区。")
    with (
        writer(project, hardware=False),
        writer(root, hardware=False) if root != project else nullcontext(),
    ):
        item = read_lesson(project, lesson_id)
        if item.verification is None:
            raise ValueError("请先用 lesson verify 完成复验。")
        if item.verification.after != _recheck(project, item):
            raise ValueError("原复验证据已过期，请重新执行 lesson verify。")
        return publish_advice(root, item, advice)
