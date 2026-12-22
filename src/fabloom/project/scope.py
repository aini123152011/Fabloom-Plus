"""管理项目长期交付范围和单次任务的模块选择。"""

import json
import tempfile
from collections.abc import Collection
from contextlib import ExitStack, nullcontext
from pathlib import Path

from ..core.errors import InactiveModule
from ..core.storage import write_json, writer
from ..models.delivery import MODULES, ModuleName, module_names
from .context import Product, contract_templates


def stage_module(stage: str) -> str:
    """确定阶段对应的交付模块。

    Args:
        stage: 当前阶段或别名。

    Returns:
        专业阶段所属模块，基础设计阶段归入硬件。
    """
    name = stage.lower()
    if name == "companion":
        return "software"
    return name if name in MODULES else "hardware"


def active_modules(product: Product, only: list[str] | None = None) -> list[ModuleName]:
    """将本轮选择限制在产品已经启用的范围内。

    Args:
        product: 产品的长期配置。
        only: 本次命令选取的模块，省略时沿用长期配置。

    Returns:
        本次可执行的模块列表。

    Raises:
        InactiveModule: 选择包含未启用模块。
    """
    selected = module_names(only) if only else product.modules
    if disabled := set(selected).difference(product.modules):
        raise InactiveModule(f"产品尚未启用 {', '.join(sorted(disabled))}，请核对交付范围。")
    return selected


def stage_allowed(stage: str, enabled: Collection[str], selected: Collection[str]) -> bool:
    """判定本轮是否覆盖阶段，整机验收必须覆盖全部已启用模块。

    Args:
        stage: 当前阶段名。
        enabled: 产品长期范围。
        selected: 本轮选定范围。

    Returns:
        该阶段是否可执行。
    """
    if stage.lower() == "acceptance":
        return set(enabled) == set(selected)
    return stage_module(stage) in selected


def require_stage(stage: str, enabled: Collection[str], selected: Collection[str]) -> None:
    """校验显式操作，避免任务或阶段参数绕过范围限制。

    Args:
        stage: 待执行阶段。
        enabled: 产品长期范围。
        selected: 本轮选定范围。

    Raises:
        InactiveModule: 阶段超出项目或本轮范围。
    """
    if stage_allowed(stage, enabled, selected):
        return
    module = stage_module(stage)
    if module not in enabled:
        raise InactiveModule(
            f"项目尚未启用 {module}。明确需要交付时运行 fabloom modules enable <工程> {module}。"
        )
    if stage.lower() == "acceptance":
        raise InactiveModule("整机验收需要完整项目范围，请按本轮目标执行具体阶段自检。")
    raise InactiveModule(f"{stage} 超出本轮范围 {', '.join(selected)}。")


def _change(project: Path, names: list[str], enable: bool, dry_run: bool) -> dict:
    """在写锁内原子更新产品配置，为指定模块补齐目录和缺失的契约。

    Args:
        project: 产品目录。
        names: 要修改的模块名。
        enable: 启用时为真，停用时为假。
        dry_run: 仅预览变动。

    Returns:
        变动前后模块及需创建的目录和契约。

    Raises:
        ValueError: 模块、目标路径或原配置无效，或发生并发修改。
    """
    requested = module_names(names)
    if not enable and "hardware" in requested:
        raise ValueError("hardware 是必需的基础模块。")
    project = project.resolve()
    path = project / "product.json"
    if path.resolve() != path:
        raise ValueError("请核对 product.json 的链接目标。")
    with nullcontext() if dry_run else writer(project, hardware=False):
        original = path.read_bytes()
        before = Product.model_validate_json(original).modules
        added = requested if enable else []
        if enable:
            after = module_names([*before, *added]) if set(added).difference(before) else before
        else:
            after = [name for name in before if name not in requested]
        templates = contract_templates(project, added)
        directories = [project / name for name in added]
        if templates:
            directories.append(project / "contracts")
        folders = []
        for folder in directories:
            if folder.resolve() != folder or (folder.exists() and not folder.is_dir()):
                raise ValueError(f"模块目录不可用 {folder}。")
            if not folder.exists():
                folders.append(folder)
        for file in templates:
            if file.resolve() != file or (file.exists() and not file.is_file()):
                raise ValueError(f"契约路径不可用 {file}。")
        missing = {file: content for file, content in templates.items() if not file.exists()}
        result = {
            "status": "pass",
            "dry_run": dry_run,
            "before": before,
            "modules": after,
            "create": [item.relative_to(project).as_posix() for item in [*folders, *missing]],
        }
        if dry_run or (before == after and not result["create"]):
            return result
        with tempfile.TemporaryDirectory(dir=project) as tmp, ExitStack() as rollback:
            for folder in folders:
                folder.mkdir()
                rollback.callback(folder.rmdir)
            for file, content in missing.items():
                with file.open("xb") as stream:
                    rollback.callback(file.unlink, missing_ok=True)
                    stream.write(content)
            if before != after:
                data = json.loads(original)
                data["modules"] = after
                candidate = Path(tmp) / path.name
                write_json(candidate, data)
            if path.read_bytes() != original:
                raise ValueError("模块变更期间 product.json 已更新，请重新核对。")
            if before != after:
                candidate.replace(path)
            rollback.pop_all()
        return result


def enable_modules(project: Path, names: list[str], dry_run: bool = False) -> dict:
    """启用产品模块并补齐目录和缺失的契约，可一次指定多个模块。

    Args:
        project: 产品目录。
        names: simulation、firmware、enclosure 或 software，支持 companion 别名。
        dry_run: 仅预览，默认写入。

    Returns:
        变更前后的范围及新增目录和契约。
    """
    return _change(project, names, True, dry_run)


def disable_modules(project: Path, names: list[str], dry_run: bool = False) -> dict:
    """停用可选交付模块，保留目录、任务和历史验收记录。

    Args:
        project: 产品目录。
        names: 要停用的模块名称。
        dry_run: 仅预览，默认写入。

    Returns:
        变更前后的范围。
    """
    return _change(project, names, False, dry_run)
