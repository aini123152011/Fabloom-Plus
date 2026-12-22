"""从产品任务、磁盘变更、原生检查和实测证据恢复设计工作。"""

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer

from ..acceptance.trials import read_trials
from ..adapters import CheckKind
from ..core import combined_status
from ..project import Product, backend_at, design_revision, product_at
from ..project.scope import active_modules, require_stage, stage_allowed
from ..project.tasks import (
    State,
    Task,
    checkpoint,
    read_tasks,
    task_changes,
    task_documents,
    task_rows,
)
from .impact import change_impact
from .knowledge import lesson_inventory


def _select(tasks: dict[str, Task], rows: dict[str, dict]) -> str | None:
    """优先恢复可执行的进行中任务和需重核的证据，其次处理待办与阻塞。

    Args:
        tasks: 按编号索引的原始记录。
        rows: 已核对前置任务和证据的摘要。

    Returns:
        同优先级中最近交接的任务编号，全部完成时返回空值。
    """
    candidates = [
        key
        for key, row in rows.items()
        if not row["waiting_for"] and (row["ready"] or row["status"] == State.BLOCKED)
    ]
    priority = {State.ACTIVE: 3, State.DONE: 2, State.TODO: 1, State.BLOCKED: 0}
    return max(
        candidates,
        key=lambda key: (priority[tasks[key].status], tasks[key].updated_at),
        default=None,
    )


@dataclass(frozen=True)
class _Handoff:
    """一次任务盘点结果。

    Attributes:
        rows: 按依赖顺序核对的任务摘要。
        selected: 本次选中的任务编号，全部完成时为空。
        baseline: 实际用于比较的交接任务。
        inputs: 当前工程输入摘要。
        documents: 基线任务的当前资料摘要。
        changes: 交接后的文件增删改，无基线时为空。
    """

    rows: dict[str, dict]
    selected: str | None
    baseline: Task | None
    inputs: dict[str, str]
    documents: dict[str, str]
    changes: dict | None


def _handoff(
    project: Path, task: str | None, product: Product, modules: Collection[str]
) -> _Handoff:
    """在同一次磁盘盘点上选择任务并比较交接基线。

    Args:
        project: 产品目录。
        task: 指定任务编号，默认按可执行状态选择。
        product: 产品的长期配置。
        modules: 本轮范围，保留范围外前置任务的证据核对。

    Returns:
        当前任务、交接基线及其差异。

    Raises:
        ValueError: 指定的任务编号无效。
    """
    tasks = read_tasks(project)
    if task is not None and task in tasks:
        require_stage(tasks[task].stage, product.modules, modules)
    rows = {
        key: row
        for key, row in task_rows(project, tasks).items()
        if stage_allowed(row["stage"], product.modules, modules)
    }
    selected = task if task is not None else _select(tasks, rows)
    if selected is not None and selected not in tasks:
        raise ValueError(f"找不到任务 {selected}。")
    inputs = checkpoint(project)
    baseline = (
        tasks[selected]
        if selected
        else max((tasks[key] for key in rows), key=lambda item: item.updated_at, default=None)
    )
    documents = task_documents(project / "tasks" / baseline.id) if baseline else {}
    changes = (
        task_changes(baseline.baseline, inputs | documents)
        if baseline and baseline.baseline
        else None
    )
    return _Handoff(rows, selected, baseline, inputs, documents, changes)


def impact(
    project: Path,
    task: str | None = None,
    snapshot: str | None = None,
    only: list[str] | None = None,
) -> dict:
    """分析任务交接后的变化，--snapshot 可追溯原生位号、网络和跨模块影响。

    Args:
        project: 产品根目录。
        task: 交接基线任务，省略两项时沿用 continue 的选择。
        snapshot: 改版前的原生快照编号，单独指定时只比较原生设计。
        only: 本次复查的模块，默认使用产品配置。

    Returns:
        变更路径、可核对的原生关联与分阶段复查命令。
    """
    product = product_at(project)
    modules = active_modules(product, only)
    baseline = None
    changes = None
    if task is not None or snapshot is None:
        handoff = _handoff(project, task, product, modules)
        baseline, changes = handoff.baseline, handoff.changes
    result = change_impact(project, product, baseline, changes, snapshot, only)
    return {"baseline_task": baseline.id if baseline else None, "changes": changes, **result}


def continue_project(
    project: Annotated[Path, typer.Argument(help="产品目录，默认当前目录。")] = Path("."),
    task: str | None = None,
    check: bool = False,
    snapshot: str | None = None,
    only: list[str] | None = None,
) -> dict:
    """恢复下一项任务，列出上次交接后的变化，--check 同时复核原生 ERC 和 DRC。

    Args:
        project: 产品根目录。
        task: 指定任务编号，默认从可执行任务中选择。
        check: 调用当前 EDA 后端核对检查状态，默认只盘点文件。
        snapshot: 可选原生快照编号，用于细化受影响的模块。
        only: 限制本轮任务和复查模块，省略时使用项目长期配置。

    Returns:
        当前任务、候选任务、原生文档、证据状态、交接差异及旧版待办。

    Raises:
        ValueError: 任务不存在、依赖无效或核对时工程变化。
    """
    product = product_at(project)
    modules = active_modules(product, only)
    if check:
        require_stage("pcb", product.modules, modules)
    handoff = _handoff(project, task, product, modules)
    rows, selected = handoff.rows, handoff.selected
    inputs, baseline, changes = handoff.inputs, handoff.baseline, handoff.changes
    affected = change_impact(project, product, baseline, changes, snapshot, only)
    backend = backend_at(project)
    native = {"schematic": backend.has_document(True), "board": backend.has_document(False)}
    files = {k: v for k, v in inputs.items() if k.startswith("hardware/")}
    checks = {}
    if check:
        kinds: tuple[CheckKind, ...] = ("erc", "drc")
        for kind in kinds:
            try:
                report = backend.check(kind, files)
            except (ValueError, OSError) as exc:
                report = {"status": "error", "reason": str(exc)}
            checks[kind] = report
        if checkpoint(project) != inputs:
            raise ValueError("原生检查期间工程已变化，请重新读取。")
    records = read_trials(project)
    revision = design_revision(project) if records else None
    replaced = {record.previous for record in records.values()}
    context_command = ["fabloom", "context", str(project)]
    if selected:
        context_command.extend(["--task", selected])
    else:
        context_command.extend(["--stage", "design" if "hardware" in modules else modules[0]])
    if only:
        context_command.extend(["--only", ",".join(modules)])
    result = {
        "product": product.name,
        "context_command": context_command,
        "modules": product.modules,
        "active_modules": modules,
        **lesson_inventory(project, trials=records, revision=revision),
        "eda": product.eda,
        "pending": product.pending,
        "task": rows[selected] if selected is not None else None,
        "ready": [key for key, row in rows.items() if row["ready"]],
        "blocked": {
            key: row["waiting_for"]
            for key, row in rows.items()
            if row["waiting_for"] or row["status"] == State.BLOCKED
        },
        "changes": changes,
        "baseline_task": baseline.id if baseline else None,
        "impact": affected,
        "documents": sorted(handoff.documents),
        "native": native,
        "files": files,
        "checks": checks,
        "trials": {
            "current": [
                key
                for key, record in records.items()
                if record.revision == revision and key not in replaced
            ],
            "stale": [key for key, record in records.items() if record.revision != revision],
        },
    }
    if check:
        states = {report["status"] for report in checks.values()}
        result["status"] = combined_status(states)
    return result
