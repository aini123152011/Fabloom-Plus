"""管理产品任务、前置依赖、验证文件与交接基线。"""

import tempfile
from datetime import UTC, datetime
from enum import StrEnum
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Annotated

from pydantic import AwareDatetime, Field

from ..core import Name, StrictModel, digest
from ..core.storage import local_file, publish_directory, write_json, writer
from .context import product_at
from .revision import revision_inputs
from .scope import require_stage, stage_allowed

TaskId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]


class State(StrEnum):
    """人工进度，依赖和证据有效性在读取时核对。"""

    TODO = "todo"
    ACTIVE = "in_progress"
    BLOCKED = "blocked"
    DONE = "done"


class Task(StrictModel):
    """产品任务的持久状态。

    Attributes:
        id: 当前产品内唯一的任务目录名。
        title: 任务目标。
        stage: 当前工程阶段。
        scope: 受影响的模块、接口或位号。
        depends_on: 前置任务编号。
        status: 记录的进度。
        next_step: 下一步或解除阻塞的条件。
        note: 交接说明或验证结论。
        evidence: 核实过的产品相对路径及文件摘要。
        baseline: 最近交接时的产品输入和文档摘要。
        updated_at: 最近交接时间，含时区。
    """

    id: TaskId
    title: Name
    stage: Name = "design"
    scope: list[Name] = []
    depends_on: list[TaskId] = []
    status: State = State.TODO
    next_step: Name | None = None
    note: Name | None = None
    evidence: dict[Name, str] = {}
    baseline: dict[str, str] = {}
    updated_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))

    def summary(self) -> dict:
        """省略内部基线，保留任务和证据。

        Returns:
            可供命令行输出的任务字段。
        """
        return self.model_dump(mode="json", exclude={"baseline"})


def task_documents(folder: Path) -> dict[str, str]:
    """计算任务正文和调研资料的摘要，跳过任务状态文件。

    Args:
        folder: 任务目录或发布前的暂存目录。

    Returns:
        按最终产品目录组织的资料摘要。
    """
    files = {}
    for path in folder.rglob("*"):
        if path.is_file() and path != folder / "task.json":
            name = path.relative_to(folder).as_posix()
            files[f"tasks/{folder.name}/{name}"] = digest(local_file(folder, name))
    return files


def checkpoint(project: Path) -> dict[str, str]:
    """收集产品版本输入与辅助设计资料的摘要。

    Args:
        project: 产品根目录。

    Returns:
        工程相对路径到文件摘要的映射。
    """
    files = revision_inputs(project)
    for name in ("decisions.md", "architecture.md"):
        if (project / name).is_file():
            files[name] = digest(project / name)
    return files


def task_order(tasks: dict[str, Task]) -> tuple[str, ...]:
    """检查所有依赖关系，包括手工修改的任务文件。

    Args:
        tasks: 按编号索引的任务。

    Returns:
        前置任务优先的遍历顺序。

    Raises:
        ValueError: 依赖缺失、重复或存在循环。
    """
    for key, task in tasks.items():
        missing = set(task.depends_on) - tasks.keys()
        if missing:
            raise ValueError(f"任务 {key} 缺少前置任务 {sorted(missing)}。")
        if len(set(task.depends_on)) != len(task.depends_on):
            raise ValueError(f"任务 {key} 重复声明依赖。")
    try:
        return tuple(TopologicalSorter({k: t.depends_on for k, t in tasks.items()}).static_order())
    except CycleError as exc:
        raise ValueError(f"任务循环依赖 {exc.args[1]}。") from exc


def read_tasks(project: Path) -> dict[str, Task]:
    """按目录读取任务，兼容仅使用产品待办的旧工程。

    Args:
        project: 产品根目录。

    Returns:
        按任务编号索引的任务集合。

    Raises:
        ValueError: 任务编号与目录不符或路径越界。
    """
    tasks = {}
    for path in sorted(local_file(project, "tasks").glob("*/task.json")):
        file = local_file(project, f"tasks/{path.parent.name}/task.json")
        task = Task.model_validate_json(file.read_bytes())
        if (
            task.id != path.parent.name
            or file != project.resolve() / "tasks" / task.id / "task.json"
        ):
            raise ValueError(f"任务目录或编号异常 {path}。")
        tasks[task.id] = task
    return tasks


def task_rows(project: Path, tasks: dict[str, Task]) -> dict[str, dict]:
    """核对证据并将前置任务的失效传递到下游。

    Args:
        project: 产品根目录。
        tasks: 本次读取的全部任务。

    Returns:
        各项任务的交接信息、失效证据及未满足的依赖。
    """
    enabled = product_at(project).modules
    rows = {}
    complete: set[str] = set()
    for key in task_order(tasks):
        task = tasks[key]
        stale = []
        for name, expected in task.evidence.items():
            path = local_file(project, name)
            if not path.is_file() or digest(path) != expected:
                stale.append(name)
        waiting = [dep for dep in task.depends_on if dep not in complete]
        if task.status == State.DONE and not waiting and not stale:
            complete.add(key)
        available = stage_allowed(task.stage, enabled, enabled)
        rows[key] = task.summary() | {
            "enabled": available,
            "waiting_for": waiting,
            "stale_evidence": stale,
            "ready": available
            and not waiting
            and task.status != State.BLOCKED
            and key not in complete,
        }
    return rows


def task_changes(before: dict[str, str], current: dict[str, str]) -> dict[str, list[str]]:
    """比较同一范围内的两份文件摘要。

    Args:
        before: 上次任务交接时记录的摘要。
        current: 当前磁盘上的摘要。

    Returns:
        按工程相对路径排序的新增、移除、修改清单。
    """
    return {
        "added": sorted(current.keys() - before.keys()),
        "removed": sorted(before.keys() - current.keys()),
        "modified": sorted(k for k in current.keys() & before.keys() if current[k] != before[k]),
    }


def task_lineage(project: Path, task: str) -> tuple[Task, dict[str, dict]]:
    """仅核对指定任务和它的全部上游证据。

    Args:
        project: 产品根目录。
        task: 当前任务编号。

    Returns:
        当前任务和按依赖顺序排列的摘要。

    Raises:
        ValueError: 找不到任务或依赖关系无效。
    """
    tasks = read_tasks(project)
    if task not in tasks:
        raise ValueError(f"找不到任务 {task}。")
    related = {task}
    for key in reversed(task_order(tasks)):
        if key in related:
            related.update(tasks[key].depends_on)
    rows = task_rows(project, {key: value for key, value in tasks.items() if key in related})
    return tasks[task], rows


def list_tasks(project: Path) -> dict:
    """列出任务、可执行状态、失效证据及旧版待办。

    Args:
        project: 产品根目录。

    Returns:
        任务列表和原有产品待办。
    """
    product = product_at(project)
    return {
        "tasks": list(task_rows(project, read_tasks(project)).values()),
        "pending": product.pending,
    }


def publish_task(project: Path, task: Task, documents: dict[str, str]) -> dict:
    """将任务和初始资料一次性发布到独立目录。

    Args:
        project: 产品根目录。
        task: 新任务。
        documents: 调用方提供的文件名和 UTF-8 初始正文。

    Returns:
        已保存的任务和目录。

    Raises:
        ValueError: 编号冲突、路径异常或依赖无效。
    """
    project = project.resolve()
    with writer(project, hardware=False):
        enabled = product_at(project).modules
        require_stage(task.stage, enabled, enabled)
        folder = project / "tasks" / task.id
        if folder.resolve() != folder or folder.exists():
            raise ValueError(f"任务目录已存在或指向其他位置 {folder}。")
        tasks = read_tasks(project)
        tasks[task.id] = task
        task_order(tasks)
        with tempfile.TemporaryDirectory(dir=project) as tmp:
            stage = Path(tmp) / task.id
            stage.mkdir()
            for name, content in documents.items():
                local_file(stage, name).write_text(content, encoding="utf-8")
            task.baseline = checkpoint(project) | task_documents(stage)
            write_json(stage / "task.json", task.model_dump(mode="json"))
            folder.parent.mkdir(exist_ok=True)
            publish_directory(stage, folder)
    return {"task": task.summary(), "directory": str(folder)}


def create_task(
    project: Path,
    task_id: str,
    title: str,
    stage: str = "design",
    scope: list[str] | None = None,
    depends_on: list[str] | None = None,
    next_step: str | None = None,
) -> dict:
    """新建轻量任务，可重复传入 --scope 和 --depends-on。

    Args:
        project: 产品根目录。
        task_id: 编号，由小写字母、数字、连字符和下划线组成。
        title: 目标说明。
        stage: 任务阶段，默认为设计。
        scope: 影响范围，默认空列表。
        depends_on: 已有的前置任务，默认无依赖。
        next_step: 首个操作，默认留空。

    Returns:
        已保存的任务和目录。
    """
    task = Task(
        id=task_id,
        title=title,
        stage=stage,
        scope=scope or [],
        depends_on=depends_on or [],
        next_step=next_step,
    )
    return publish_task(project, task, {})


def update_task(
    project: Path,
    task_id: str,
    status: State | None = None,
    next_step: str | None = None,
    note: str | None = None,
    evidence: list[str] | None = None,
    stage: str | None = None,
    scope: list[str] | None = None,
    depends_on: list[str] | None = None,
    clear_dependencies: bool = False,
) -> dict:
    """记录交接基线，更新进度、下一步、依赖和验证证据。

    Args:
        project: 产品根目录。
        task_id: 已有任务编号。
        status: 新进度，默认沿用。
        next_step: 后续步骤或阻塞条件，完成时默认清空。
        note: 交接说明或验证结论，默认沿用。
        evidence: 重新核实过的证据相对路径列表，提供时替换整组，省略时保留原摘要。
        stage: 当前阶段，默认沿用。
        scope: 影响范围，提供时替换原列表。
        depends_on: 前置任务编号，提供时替换原列表。
        clear_dependencies: 显式移除所有依赖，默认关闭。

    Returns:
        已保存的任务及前置条件核对结果。

    Raises:
        ValueError: 任务不存在、依赖未满足或证据无效。
    """
    project = project.resolve()
    with writer(project, hardware=False):
        enabled = product_at(project).modules
        tasks = read_tasks(project)
        if task_id not in tasks:
            raise ValueError(f"找不到任务 {task_id}。")
        if clear_dependencies and depends_on:
            raise ValueError("清除依赖与指定前置任务只能选择一项。")
        data = tasks[task_id].model_dump()
        updates = dict(
            status=status,
            next_step=next_step,
            note=note,
            stage=stage,
            scope=scope,
            depends_on=[] if clear_dependencies else depends_on,
        )
        data.update({k: v for k, v in updates.items() if v is not None})
        if status == State.DONE and next_step is None:
            data["next_step"] = None
        if evidence:
            data["evidence"] = {}
            for name in evidence:
                path = local_file(project, name)
                if not path.is_file() or not path.stat().st_size or path.name == "task.json":
                    raise ValueError(f"请提供有效的工程证据文件 {name}。")
                data["evidence"][path.relative_to(project).as_posix()] = digest(path)
        task = Task.model_validate(data)
        if stage is not None or task.status in (State.ACTIVE, State.DONE):
            require_stage(task.stage, enabled, enabled)
        tasks[task_id] = task
        task.updated_at = datetime.now(UTC)
        folder = project / "tasks" / task_id
        task.baseline = checkpoint(project) | task_documents(folder)
        row = task_rows(project, tasks)[task_id]
        if task.status in (State.ACTIVE, State.DONE) and row["waiting_for"]:
            raise ValueError(f"请先完成或复核前置任务 {row['waiting_for']}。")
        if task.status == State.DONE and row["stale_evidence"]:
            raise ValueError(f"请重新核对证据 {row['stale_evidence']}。")
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            path = Path(tmp) / "task.json"
            write_json(path, task.model_dump(mode="json"))
            path.replace(folder / "task.json")
    return {"task": row}
