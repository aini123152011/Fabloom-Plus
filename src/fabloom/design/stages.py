"""按任务阶段选择工程契约、专业技能、规则和交接资料。"""

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer

from ..core import digest
from ..core.storage import local_file
from ..models.delivery import ARTIFACT_CONTRACTS, MODULES
from ..project.context import CONTRACT_NAMES, get_project_context, product_at
from ..project.scope import active_modules, require_stage, stage_module
from ..project.tasks import Task, task_changes, task_documents, task_lineage
from ..rules import RULES
from .knowledge import guidance
from .library import list_modules


@dataclass(frozen=True)
class Stage:
    """专业阶段需要的输入和复查依据。

    Attributes:
        skills: 按使用顺序列出的技能后缀。
        contracts: 需要读取的契约文件名。
        rules: 适用的规则阶段，通用规则自动保留。
        evidence: 应定位的其他工程相对路径。
        required: 该阶段必须提供的契约名，其余契约按已有资料读取。
    """

    skills: tuple[str, ...]
    contracts: tuple[str, ...]
    rules: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    required: tuple[str, ...] = ()


_PINS = ARTIFACT_CONTRACTS["firmware"]
_SIZE = ARTIFACT_CONTRACTS["enclosure"]
_LIMITS = "constraints.json"
_BUDGET = "cost.json"
_PROTOCOL = ARTIFACT_CONTRACTS["software"]
_PLAN = "qualification.json"
_ALL_RULES = ("contracts", "schematic", "pcb", "sourcing", "manufacturing")
STAGES = {
    "brainstorm": Stage(("brainstorm", "sourcing"), (_SIZE, _BUDGET), ("sourcing",)),
    "design": Stage(("design",), CONTRACT_NAMES, ("contracts",)),
    "contracts": Stage(("electrical",), (_PINS, _LIMITS, _SIZE, _PROTOCOL), ("contracts",)),
    "electrical": Stage(
        ("datasheet", "electrical"), (_PINS, _LIMITS), ("contracts",), required=(_LIMITS,)
    ),
    "pinmux": Stage(
        ("electrical", "datasheet"), (_PINS, _LIMITS), ("contracts",), required=(_PINS,)
    ),
    "schematic": Stage(("schematic", "review"), (_PINS, _LIMITS), ("schematic",)),
    "pcb": Stage(("pcb", "review"), (_PINS, _SIZE, _LIMITS), ("pcb",)),
    "emc": Stage(("pcb",), (_PINS, _SIZE, _LIMITS), ("pcb",), required=(_LIMITS,)),
    "sourcing": Stage(("sourcing", "datasheet"), (_BUDGET,), ("sourcing",), ("sourcing.json",)),
    "simulation": Stage(("simulation",), (_LIMITS, _PINS), evidence=(_PLAN,)),
    "firmware": Stage(
        ("firmware", "electrical"),
        (_PINS, _PROTOCOL),
        ("contracts",),
        (_PLAN,),
        (_PINS,),
    ),
    "enclosure": Stage(("enclosure",), (_SIZE,), ("contracts",), (_PLAN,), (_SIZE,)),
    "software": Stage(("companion",), (_PROTOCOL,), evidence=(_PLAN,), required=(_PROTOCOL,)),
    "review": Stage(("review",), CONTRACT_NAMES, ("contracts", "schematic", "pcb")),
    "manufacturing": Stage(
        ("review", "sourcing"),
        CONTRACT_NAMES,
        ("manufacturing", "sourcing"),
        ("production/manifest.json", "sourcing.json"),
    ),
    "acceptance": Stage(
        ("review",),
        CONTRACT_NAMES,
        _ALL_RULES,
        (_PLAN, "production/manifest.json", "sourcing.json"),
    ),
}
_ALIASES = {
    "power": "electrical",
    "routing": "emc",
    "bom": "sourcing",
    "cost": "sourcing",
    "companion": "software",
}


def list_delivery_modules(
    project: Annotated[Path, typer.Argument(help="产品目录，默认当前目录。")] = Path("."),
) -> dict:
    """列出产品已启用和可添加的模块、阶段及技能入口。

    Args:
        project: 产品目录，默认当前目录。

    Returns:
        长期范围、可选模块及其阶段和契约信息。
    """
    product = product_at(project)
    return {
        "product": product.name,
        "modules": product.modules,
        "disabled": [name for name in MODULES if name not in product.modules],
        "stages": {
            key: {
                "module": stage_module(key),
                "skills": [f"fabloom-{name}" for name in profile.skills],
                "required": profile.required,
            }
            for key, profile in STAGES.items()
        },
    }


def canonical_stage(name: str) -> str:
    """统一任务和影响分析使用的阶段别名。

    Args:
        name: 任务或命令行中的阶段名。

    Returns:
        对应阶段名，未知名称保留小写形式供调用方诊断。
    """
    key = name.lower()
    return _ALIASES.get(key, key)


def resolve_stage(
    project: Path,
    task: str | None,
    stage: str | None,
    *,
    enabled: Collection[str],
    selected: Collection[str],
) -> tuple[str, Task | None, dict]:
    """从任务或显式阶段选择同一套上下文和检查。

    Args:
        project: 产品根目录。
        task: 可选的任务编号。
        stage: 本轮阶段，提供时优先于任务的记录。
        enabled: 产品启用的模块。
        selected: 本轮允许的模块。

    Returns:
        标准阶段名、任务和已核对证据的上游及当前任务摘要。

    Raises:
        ValueError: 任务无效或阶段没有对应的复查流程。
    """
    record, rows = task_lineage(project, task) if task is not None else (None, {})
    name = stage if stage is not None else record.stage if record else ""
    key = canonical_stage(name)
    if key not in STAGES:
        raise ValueError(f"请为当前任务指定 --stage，支持 {', '.join(STAGES)}。收到 {name!r}。")
    if record:
        require_stage(record.stage, enabled, selected)
    require_stage(key, enabled, selected)
    return key, record, rows


def stage_contracts(stage: str, eda: str) -> tuple[str, ...]:
    """补充专业版回读需要的独立文档清单。

    Args:
        stage: 标准阶段名。
        eda: 编辑器标识。

    Returns:
        需要从产品目录读取的契约名。
    """
    names = STAGES[stage].contracts
    if eda == "easyeda" and stage not in ("brainstorm", "software") and "easyeda.json" not in names:
        return (*names, "easyeda.json")
    return names


def _excerpts(project: Path, documents: dict[str, str]) -> dict[str, str]:
    """按任务正文、方案和调研的顺序读取有限长度的文本。

    Args:
        project: 产品根目录。
        documents: 当前任务目录的文件名与摘要。

    Returns:
        最多 16000 个字符的文本摘录，其他附件仅保留索引。
    """
    result = {}
    remaining = 16000
    for name in sorted(documents, key=lambda path: (path.count("/"), path)):
        if not remaining or Path(name).suffix.lower() not in (".md", ".txt", ".json"):
            continue
        with local_file(project, name).open(encoding="utf-8-sig", errors="replace") as stream:
            text = stream.read(min(remaining, 6000))
            result[name] = text + ("…" if stream.read(1) else "")
            remaining -= len(text)
    return result


def stage_context(
    project: Path, task: str | None = None, stage: str | None = None, only: list[str] | None = None
) -> dict:
    """读取完整工程，或用 --task、--stage 加载本轮契约、规则、技能和任务资料。

    Args:
        project: 产品根目录。
        task: 当前任务编号，默认省略任务资料。
        stage: 本轮阶段，默认使用任务阶段，两项均省略时读取完整上下文。
        only: 本次选取的模块，可重复传入，默认使用产品范围。

    Returns:
        工程上下文。指定范围时附带上游证据、资料摘录和所选输入的交接差异。
    """
    product = product_at(project)
    selected = active_modules(product, only)
    if task is None and stage is None:
        return get_project_context(project, selected=selected) | {"active_modules": selected}
    key, record, rows = resolve_stage(
        project, task, stage, enabled=product.modules, selected=selected
    )
    profile = STAGES[key]
    names = stage_contracts(key, product.eda)
    context = get_project_context(project, contract_names=names, selected=selected)
    evidence = list(profile.evidence)
    if key == "brainstorm" and record:
        evidence.append(f"tasks/{record.id}/proposal.json")
    expected = [f"contracts/{name}" for name in profile.required] + evidence
    paths = ["product.json", "spec.md", "architecture.md", "decisions.md", *evidence]
    paths.extend(f"contracts/{name}" for name in names)
    documents = task_documents(project / "tasks" / record.id) if record else {}
    changes = None
    if record and record.baseline:
        prefix = f"tasks/{record.id}/"
        before = {
            name: value
            for name, value in record.baseline.items()
            if name in paths or name.startswith(("hardware/", prefix))
        }
        current = {name: digest(project / name) for name in paths if (project / name).is_file()}
        changes = task_changes(before, current | context["files"] | documents)
    scope = set(record.scope) if record else set()
    info = guidance(project, {key, *profile.rules}, scope)
    if key in {"brainstorm", "design", "schematic"}:
        info.update(list_modules(project))
    rules = [rule for rule in RULES if rule["stage"] in (*profile.rules, "all")]
    scopes = scope.intersection(str(rule["scope"]) for rule in rules if rule["scope"] != "all")
    return context | {
        "active_modules": selected,
        "stage": key,
        "task": rows.pop(record.id) if record else None,
        "dependencies": rows,
        "skills": [f"fabloom-{name}" for name in profile.skills],
        "rules": [rule for rule in rules if not scopes or rule["scope"] in scopes | {"all"}]
        + info.pop("advice"),
        **info,
        "evidence": [name for name in evidence if (project / name).is_file()],
        "missing": [name for name in expected if not (project / name).is_file()],
        "documents": sorted(documents),
        "excerpts": _excerpts(project, documents),
        "changes": changes,
    }
