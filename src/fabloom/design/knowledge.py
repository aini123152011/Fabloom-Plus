"""管理工程复盘档案与独立于客户端安装清单的工作区经验。"""

import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from ..acceptance.trials import Trial, read_trials
from ..core import Name, StrictModel, digest
from ..core.storage import local_file, writer
from ..project import design_revision, product_at
from ..project.tasks import TaskId
from ..rules import get_design_rules
from ..workspace import skill_root
from ..workspace.files import _commit, _read
from ..workspace.library import LESSONS, library_root, load_record, record_digest, save_record

_ARCHIVE = "audit/lessons"
_REFERENCES = {
    "board-origin-and-branches": ("pcb",),
    "schematic-zoning-and-readability": ("schematic",),
    "usb-shift": ("pcb", "enclosure"),
    "via-and-plane": ("pcb",),
}
Fingerprint = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class Source(StrictModel):
    """复盘问题的适用条件及再次运行同一检查的参数。

    Attributes:
        product: 来源工程名称。
        eda: 原生编辑器。
        task: 关联任务编号，独立复盘时为空。
        stage: 标准工程阶段。
        scope: 任务范围或适用模块，all 表示该阶段通用。
        check: 阶段检查路径、换料或实测。
        quantity: 采购板数，默认 5 块。
        trial: 首次失败的实测记录编号。
        snapshot: 换料前的原生快照编号。
        ref: 换料位号。
    """

    product: Name
    eda: Literal["kicad", "easyeda"]
    task: TaskId | None = None
    stage: Name
    scope: Name
    check: Name
    quantity: int = Field(default=5, gt=0)
    trial: Fingerprint | None = None
    snapshot: str | None = Field(default=None, pattern="^[a-zA-Z0-9-]+$")
    ref: Name | None = None


class Evidence(StrictModel):
    """一次实际检查的版本与判据。

    Attributes:
        revision: 本次检查对应的设计指纹。
        result: 原始子检查或封存实测判定。
        criteria: 需跨版本保持一致的判据与对象。
        files: 额外核对的原生文件、专业版报告与快照摘要。
    """

    revision: Fingerprint
    result: dict
    criteria: dict
    files: dict[Name, Fingerprint] = {}


class Verification(StrictModel):
    """针对已记录问题的修正和复验依据。

    Attributes:
        cause: 人工确认的根因。
        fix: 实际实施的修正。
        after: 修正后通过的同项检查。
    """

    cause: Name
    fix: Name
    after: Evidence


class Lesson(StrictModel):
    """一条可重复复验的工程记录。

    Attributes:
        source: 复盘来源和适用范围。
        before: 首次发现问题或换料时的原始依据。
        verification: 最近一次通过的复验，未通过时为空。
    """

    source: Source
    before: Evidence
    verification: Verification | None = None

    @property
    def id(self) -> str:
        """根据首次证据生成稳定编号，使重复采集保留已有复验。

        Returns:
            用于工程记录及工作区索引的编号。
        """
        return record_digest(self.model_dump(mode="json", exclude={"verification"}))[:20]


class Advice(StrictModel):
    """跨工程可见的建议与来源索引。

    Attributes:
        source: 来源工程、检查方式和适用范围。
        lesson: 来源复盘编号。
        revision: 复验通过时的版本。
        proof: 完整工程复盘的摘要。
        cause: 已确认的根因。
        advice: 复用时需要执行的核对动作。
    """

    source: Source
    lesson: str = Field(pattern="^[0-9a-f]{20}$")
    revision: Fingerprint
    proof: Fingerprint
    cause: Name
    advice: Name

    def rule(self) -> dict:
        """将工作区建议投影为只供人工核验的规则。

        Returns:
            带来源索引和复验指纹的规则目录项。
        """
        return {
            "rule_id": f"LESSON_{self.lesson}",
            "stage": self.source.stage,
            "scope": self.source.scope,
            "component": "all",
            "severity": "warning",
            "description": self.cause,
            "remediation": self.advice,
            "capability": "manual_review",
            "basis": f"{self.source.product} / {self.source.check} / {self.lesson}",
            "revision": self.revision,
            "proof": self.proof,
            "eda": self.source.eda,
        }


def _path(folder: str, key: str) -> str:
    """限定命令行输入只能选择现有格式的复盘编号。

    Args:
        folder: 工程档案或工作区经验目录。
        key: 复盘编号。

    Returns:
        相对存储路径。

    Raises:
        ValueError: 复盘编号不合法。
    """
    if not re.fullmatch("[0-9a-f]{20}", key):
        raise ValueError("复盘编号无效。")
    return f"{folder}/{key}.json"


def _load[T: (Lesson, Advice)](root: Path, path: str, model: type[T]) -> T:
    """校验档案字段、内容指纹与所在文件名。

    Args:
        root: 工程或工作区根目录。
        path: 已核对的相对文件名。
        model: 预期的记录类型。

    Returns:
        校验完成的档案。

    Raises:
        ValueError: 文件缺失、记录损坏或被移到其他编号。
    """
    item = load_record(root, path, model)
    key = item.id if isinstance(item, Lesson) else item.lesson
    if key != Path(path).stem:
        raise ValueError(f"复盘证据摘要不符 {path}。")
    return item


def read_lesson(project: Path, key: str) -> Lesson:
    """按编号读取本工程的复盘记录。

    Args:
        project: 产品根目录。
        key: 复盘编号。

    Returns:
        含首次证据和最近复验的记录。

    Raises:
        ValueError: 工程名或原生编辑器与记录不符。
    """
    item = _load(project, _path(_ARCHIVE, key), Lesson)
    product = product_at(project)
    if (item.source.product, item.source.eda) != (product.name, product.eda):
        raise ValueError("复盘记录与当前产品或编辑器不匹配。")
    return item


def save_lesson(project: Path, item: Lesson, previous: Lesson | None = None) -> Lesson:
    """保留重复采集的原记录，仅允许基于同一条档案更新复验。

    Args:
        project: 已持有写锁的工程。
        item: 新采集或复验后的记录。
        previous: 开始复验时的档案，首次采集时省略。

    Returns:
        最终保存的档案。

    Raises:
        ValueError: 复验期间档案被改动。
    """
    path = _path(_ARCHIVE, item.id)
    raw = _read(project, path)
    if raw is not None:
        existing = read_lesson(project, item.id)
        if previous is None or existing == item:
            return existing
        if previous != existing:
            raise ValueError("复验期间档案发生变化。")
    elif previous is not None:
        raise ValueError("复验期间原档案已被移除。")
    save_record(project, path, item, raw)
    return item


def publish_advice(root: Path, item: Lesson, advice: str) -> dict:
    """发布已通过复验的工程经验，避免同号建议被覆盖。

    Args:
        root: 已持有写锁的工作区。
        item: 刚重新核实的工程复盘。
        advice: 供其他项目复核的操作建议。

    Returns:
        实际发布的人工复核规则。

    Raises:
        ValueError: 缺少有效复验或相同编号已发布不同内容。
    """
    verified = item.verification
    if verified is None or verified.after.result.get("status") != "pass":
        raise ValueError("请先完成复验。")
    entry = Advice(
        source=item.source,
        lesson=item.id,
        revision=verified.after.revision,
        proof=record_digest(item.model_dump(mode="json")),
        cause=verified.cause,
        advice=advice,
    )
    path = _path(LESSONS, item.id)
    if _read(root, path) is None:
        save_record(root, path, entry, None)
    elif _load(root, path, Advice) != entry:
        raise ValueError("该经验已发布不同内容，请核实后用 lesson retire 撤回旧建议。")
    return {"status": "pass", "rule": entry.rule(), "path": str(root / path)}


def retire_advice(workspace: Path, lesson_id: str) -> dict:
    """撤回工作区建议，保留来源工程的复盘证据。

    Args:
        workspace: 发布时的工作区根目录。
        lesson_id: 复盘编号。

    Returns:
        已撤回的编号，重复执行时标记为未发生变更。
    """
    root = workspace.resolve()
    path = _path(LESSONS, lesson_id)
    with writer(root, hardware=False):
        raw = _read(root, path)
        if raw is not None:
            _load(root, path, Advice)
            _commit(root, {path: (raw, None)})
    return {"status": "pass", "lesson": lesson_id, "changed": raw is not None}


def guidance(project: Path, stages: set[str], scopes: set[str]) -> dict:
    """为当前阶段选择内置资料和工作区建议，隔离损坏的建议。

    Args:
        project: 产品或工作区内的查询目录。
        stages: 适用阶段集合，空集表示全部。
        scopes: 任务标签，空集表示查看阶段内全部建议。

    Returns:
        参考资料、人工复核规则和读取警告。
    """
    root = library_root(project)
    refs, rules, warnings = [], [], []
    for key, matches in _REFERENCES.items():
        if stages and stages.isdisjoint(matches):
            continue
        file = skill_root().parent / f"knowledge/lessons/{key}.md"
        if file.is_file():
            title, _, body = file.read_text(encoding="utf-8-sig").partition("\n")
            refs.append(
                {"title": title.lstrip("# "), "path": str(file), "excerpt": body.strip()[:320]}
            )
    if root:
        for path in sorted((root / LESSONS).glob("*.json")):
            try:
                entry = _load(root, _path(LESSONS, path.stem), Advice)
            except (ValueError, OSError):
                warnings.append(f"工作区经验 {path.name} 无法核实，已跳过。")
                continue
            if stages and entry.source.stage not in stages:
                continue
            if scopes and entry.source.scope not in scopes | {"all"}:
                continue
            rules.append(entry.rule())
    return {"lesson_refs": refs, "advice": rules, "lesson_warnings": warnings}


def design_rules(
    stage: str | None = None,
    component: str | None = None,
    scope: str | None = None,
    project: Path | None = None,
) -> dict:
    """按阶段、器件和范围查询规则，--project 指定工作区内的工程。

    Args:
        stage: 规则阶段，默认全部。
        component: 器件类别，默认全部。
        scope: 任务或网络用途，默认全部。
        project: 查询起点，默认当前目录。

    Returns:
        规则目录与相关内置资料。
    """
    builtin = get_design_rules(stage, component, scope)["rules"]
    info = guidance(project or Path.cwd(), {stage} if stage else set(), {scope} if scope else set())
    return {"rules": [*builtin, *info.pop("advice")], **info}


def list_lessons(project: Path, details: bool = False) -> dict:
    """列出本工程的复盘，--details 展开原始判据和修正记录。

    Args:
        project: 产品根目录。
        details: 默认只返回状态和来源。

    Returns:
        本轮待复验、版本过期和已有复验的档案，以及无法读取的文件。
    """
    product_at(project)
    return lesson_inventory(project, details)


def lesson_inventory(
    project: Path,
    details: bool = False,
    trials: dict[str, Trial] | None = None,
    revision: str | None = None,
) -> dict:
    """复用交接时已经校验的实测记录与版本，独立检查档案有效性。

    Args:
        project: 产品根目录。
        details: 展开完整记录。
        trials: 交接已核实的实测记录，独立查询时按需读取。
        revision: 已计算的工程版本，缺省时按需读取。

    Returns:
        复盘列表和无效证据警告。
    """
    records, warnings = [], []
    for file in sorted((project / _ARCHIVE).glob("*.json")):
        try:
            item = read_lesson(project, file.stem)
        except (ValueError, OSError):
            warnings.append(f"请核对复盘证据 {file.name}。")
            continue
        state = "open"
        if item.verification:
            revision = revision or design_revision(project)
            after = item.verification.after
            current = after.revision == revision
            try:
                if item.source.trial:
                    if trials is None:
                        trials = read_trials(project)
                    key = after.result.get("record")
                    current = (
                        current
                        and key in trials
                        and all(t.previous != key for t in trials.values())
                    )
                for name, expected in after.files.items():
                    path = local_file(project, name)
                    if not path.is_file() or digest(path) != expected:
                        current = False
                        break
            except (ValueError, OSError):
                warnings.append(f"复盘 {item.id} 的复验证据已损坏，请重新核实。")
                current = False
            state = "verified" if current else "stale"
        data = item.model_dump(mode="json") if details else {"source": item.source.model_dump()}
        records.append({"id": item.id, "state": state, **data})
    return {"lessons": records, "lesson_warnings": warnings}
