"""按客户端管理工作区技能与参考资源，隔离产品数据及用户配置。"""

import os
import stat
import tempfile
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

import typer
from pydantic import Field, ValidationError

from . import __version__
from .adapters.kicad.author import StrictModel
from .agents import AGENTS, ALIASES, detect_agents
from .integration import skill_files, skill_root
from .project import writer

MANIFEST = ".fabloom/manifest.json"
Workspace = Annotated[Path, typer.Argument(help="工作区目录，默认当前目录。")]
Agents = Annotated[
    list[str] | None, typer.Option("--agent", "-a", help="客户端标识，可重复或用逗号分隔。")
]
All = Annotated[bool, typer.Option("--all", help="选择全部客户端和通用入口。")]


class Managed(StrictModel):
    """一项安装记录，仅跟踪受管内容。

    Attributes:
        digest: 文件原始字节的 SHA-256。
        owned: 本工具创建的内容才允许更新和卸载。
    """

    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    owned: bool


class Manifest(StrictModel):
    """工作区所选客户端和去重后的安装文件索引。

    Attributes:
        format_version: 安装清单格式版本。
        version: 上次成功安装的 Fabloom 版本。
        agents: 客户端标识到技能目录的映射。
        files: 相对文件名到安装记录的映射。
    """

    format_version: Literal[2] = 2
    version: str = __version__
    agents: dict[str, str] = {}
    files: dict[str, Managed] = {}


def _file(root: Path, name: str) -> Path:
    """限制工作区文件位置，防止沿目录链接写入其他工程。

    Args:
        root: 已解析的工作区根目录。
        name: 工具生成的相对路径。

    Returns:
        经过逐级检查的绝对路径。

    Raises:
        ValueError: 路径越界、存在链接或目标为特殊文件。
    """
    target = root / name
    if Path(name).anchor or ".." in Path(name).parts:
        raise ValueError(f"文件超出工作区 {name}")
    current = root
    for part in Path(name).parts:
        current = current / part
        if current.is_symlink() or current.is_junction():
            raise ValueError(f"请核对工作区内的链接 {name}")
    if target.exists() and not target.is_file():
        raise ValueError(f"预期普通文件 {name}")
    return target


def _read(root: Path, name: str) -> bytes | None:
    """读取普通文件并区分尚未安装与空文件。

    Args:
        root: 已解析的工作区目录。
        name: 工作区相对文件名。

    Returns:
        原始字节，文件缺失时返回 None。
    """
    path = _file(root, name)
    return path.read_bytes() if path.exists() else None


def _replace(root: Path, name: str, data: bytes | None) -> None:
    """通过相邻临时文件替换单个文件，沿用已有的访问权限。

    Args:
        root: 工作区目录。
        name: 已核对的工作区相对路径。
        data: 写入字节，None 表示移除该受管文件。
    """
    path = _file(root, name)
    if data is None:
        path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        if path.exists():
            temp.chmod(stat.S_IMODE(path.stat().st_mode))
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _commit(root: Path, changes: dict[str, tuple[bytes | None, bytes | None]]) -> None:
    """先核对读写间的并发修改，失败时逆序恢复本次已写文件。

    Args:
        root: 已加写锁的工作区。
        changes: 按实际写入顺序排列的原始内容和新内容，清单最后写入。

    Raises:
        ValueError: 写入期间其他进程改动文件或回滚无法安全完成。
        OSError: 文件系统写入失败。
    """
    applied: list[str] = []
    try:
        for name, (before, after) in changes.items():
            if _read(root, name) != before:
                raise ValueError(f"操作期间文件已变化 {name}")
            _replace(root, name, after)
            applied.append(name)
    except (OSError, ValueError) as exc:
        unresolved = []
        for name in reversed(applied):
            before, after = changes[name]
            try:
                if _read(root, name) == after:
                    _replace(root, name, before)
                else:
                    unresolved.append(name)
            except (ValueError, OSError):
                unresolved.append(name)
        if unresolved:
            raise ValueError(f"请复核回滚期间发生变化的文件 {unresolved}") from exc
        raise
    # 仅清理由本次删除产生的空技能目录。用户附加文件会使 rmdir 自动保留目录。
    directories = {
        (root / name).parent
        for name, (_, after) in changes.items()
        if after is None and (name.endswith("/SKILL.md") or "/references/" in name)
    }
    for directory in sorted(directories, key=lambda path: len(path.parts), reverse=True):
        try:
            directory.rmdir()
        except OSError:
            pass


def install_skill_files(workspace: Path) -> dict:
    """补齐通用技能及随附资料。

    Args:
        workspace: 目标工作区。

    Returns:
        安装目录与技能名列表。

    Raises:
        ValueError: 同名技能缺少入口、内容冲突或路径含链接。
    """
    root = workspace.resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / ".agents/skills"
    files = skill_files()
    changes: dict[str, tuple[bytes | None, bytes | None]] = {}
    with writer(root):
        for name, data in files.items():
            path = f".agents/skills/{name}"
            current = _read(root, path)
            if current == data:
                continue
            if current is not None or (
                name.endswith("/SKILL.md") and (root / path).parent.exists()
            ):
                raise ValueError(f"检测到已有技能内容不同，请先核对 {path}")
            changes[path] = (None, data)
        _commit(root, changes)
    return {"directory": str(target), "skills": sorted({name.partition("/")[0] for name in files})}


def _lessons() -> dict[str, bytes]:
    """读取源码和发行包共用的工程经验。

    Returns:
        以工作区相对路径为键、Markdown 原文为值的文件映射。
    """
    folder = skill_root().parent / "knowledge/lessons"
    return {
        f".fabloom/knowledge/lessons/{path.name}": path.read_bytes() for path in folder.glob("*.md")
    }


def _select(root: Path, agent: list[str] | None, all_agents: bool) -> list[str]:
    """解析重复选项、逗号列表与常用客户端别名。

    Args:
        root: 供自动检测的工作区。
        agent: 客户端选项列表，省略时自动检测。
        all_agents: 选择所有支持的客户端。

    Returns:
        去重后的规范化客户端标识。

    Raises:
        ValueError: 客户端名称无效或选项互斥。
    """
    if all_agents and agent:
        raise ValueError("--all 与 --agent 只能选择一项。")
    if all_agents:
        return list(AGENTS)
    if not agent:
        return detect_agents(root) or ["universal"]
    values = [part.strip().lower() for item in agent for part in item.split(",")]
    keys = sorted({ALIASES.get(value, value) for value in values})
    if unknown := set(keys) - AGENTS.keys():
        raise ValueError(f"未知客户端 {sorted(unknown)}，可用 fabloom agents 查看列表。")
    return keys


def _load(root: Path) -> tuple[bytes | None, Manifest]:
    """读取安装记录，按内置登记表核对客户端的技能目录。

    Args:
        root: 工作区根目录。

    Returns:
        原始清单字节与解析后的安装记录。

    Raises:
        ValueError: 清单格式无效、客户端未知或技能目录与登记表不符。
    """
    raw = _read(root, MANIFEST)
    if raw is None:
        return None, Manifest()
    try:
        state = Manifest.model_validate_json(raw)
    except ValidationError as exc:
        raise ValueError(f"安装清单格式不兼容或内容无效，请核对 {MANIFEST}。") from exc
    for key, path in state.agents.items():
        if key not in AGENTS or path != AGENTS[key].skills:
            raise ValueError(f"客户端清单异常 {key}")
    return raw, state


def installed_agents(root: Path) -> set[str]:
    """在显示追加菜单前读取工作区已登记的客户端。

    Args:
        root: 已解析的目标工作区，允许尚未创建。

    Returns:
        已安装客户端的标识集合，新工作区返回空集合。

    Raises:
        ValueError: 安装清单或工作区路径异常。
    """
    _, state = _load(root)
    return set(state.agents)


def _hash(data: bytes | None) -> str | None:
    """计算受管文件的 SHA-256 摘要。

    Args:
        data: 技能或参考文件的原始字节，文件缺失时传入 None。

    Returns:
        十六进制摘要，内容缺失时返回 None。
    """
    if data is None:
        return None
    return sha256(data).hexdigest()


def _resources(agents: dict[str, str]) -> dict[str, bytes]:
    """按实际技能路径去重，共用目录只安装一份。

    Args:
        agents: 已启用的客户端与技能目录。

    Returns:
        技能和参考文件到目标内容的映射。

    Raises:
        ValueError: 安装包中缺少技能。
    """
    if not agents:
        return {}
    sources = skill_files()
    files = _lessons()
    for folder in set(agents.values()):
        for name, data in sources.items():
            files[f"{folder}/{name}"] = data
    return files


def _plan(
    root: Path, previous: Manifest, selected: dict[str, str]
) -> tuple[Manifest, dict, list[str]]:
    """比较目标、上次安装和磁盘内容，生成一次性写入计划。

    Args:
        root: 目标工作区。
        previous: 经校验的原安装清单。
        selected: 操作后需要保留的客户端。

    Returns:
        新清单、文件变更和冲突路径。已有同内容文件归原用户所有。
    """
    state = Manifest(agents=selected)
    wanted = _resources(selected)
    active = wanted.keys()
    allowed = _resources(previous.agents).keys() | active
    if extra := previous.files.keys() - allowed:
        raise ValueError(f"安装清单含未登记的文件 {sorted(extra)}")
    changes: dict[str, tuple[bytes | None, bytes | None]] = {}
    conflicts = []
    for name in sorted(active | previous.files.keys()):
        old = previous.files.get(name)
        before = _read(root, name)
        current = _hash(before)
        target = _hash(wanted.get(name))
        if target is None and (not old or not old.owned or current is None):
            continue
        if (
            current != target
            and current is not None
            and (not old or not old.owned or old.digest != current)
        ):
            conflicts.append(name)
            continue
        if target is not None:
            state.files[name] = Managed(
                digest=target,
                owned=current is None or bool(old and old.owned),
            )
        if current == target:
            continue
        changes[name] = (before, wanted.get(name))
    return state, changes, conflicts


def _manage(
    workspace: Path,
    action: str,
    agent: list[str] | None,
    all_agents: bool,
    dry_run: bool,
) -> dict:
    """协调工作区安装、升级、修复和按客户端卸载。

    Args:
        workspace: 工程目录。
        action: 工作区操作。
        agent: 指定的客户端列表。
        all_agents: 选择全部客户端。
        dry_run: 只生成操作计划。

    Returns:
        受影响的文件、冲突和技能路径。

    Raises:
        ValueError: 目标目录、版本或参数无效。
    """
    root = workspace.resolve()
    requested = _select(root, agent, all_agents) if action == "setup" else []
    if action == "setup" and not dry_run:
        root.mkdir(parents=True, exist_ok=True)
    if not root.is_dir() and not (action == "setup" and dry_run):
        raise ValueError(f"工作区不存在 {root}")
    with nullcontext() if dry_run else writer(root):
        raw, previous = _load(root)
        if raw is None and action != "setup":
            return {"status": "missing", "reason": "请先执行 fabloom setup。"}
        selected = previous.agents.copy()
        if action == "setup":
            selected.update({key: AGENTS[key].skills for key in requested})
        elif action == "uninstall":
            for key in _select(root, agent, False) if agent else previous.agents:
                selected.pop(key, None)
        state, changes, conflicts = _plan(root, previous, selected)
        new = (state.model_dump_json(indent=2) + "\n").encode() if selected else None
        if raw != new:
            changes[MANIFEST] = (raw, new)
        result: dict[str, Any] = {
            "status": "fail" if conflicts else "pass",
            "action": action,
            "dry_run": dry_run,
            "version": __version__,
            "workspace": str(root),
            "agents": selected,
            "changes": list(changes),
            "conflicts": conflicts,
        }
        if conflicts or dry_run:
            return result
        if action in ("setup", "update", "repair"):
            backup = f".fabloom/backups/{uuid4().hex}"
            saved = {
                f"{backup}/{name}": (None, before)
                for name, (before, _) in changes.items()
                if before is not None
            }
            if saved:
                result["backup"] = backup
                changes = saved | changes
        _commit(root, changes)
        return result


def setup(
    workspace: Workspace = Path("."),
    agent: Agents = None,
    all_agents: All = False,
    dry_run: bool = False,
) -> dict:
    """为一个或多个 Agent 安装技能和参考资料。

    Args:
        workspace: 工作区目录，默认当前目录。
        agent: 客户端标识，省略时自动检测。
        all_agents: 安装所有适配器。
        dry_run: 只预览文件变更。

    Returns:
        安装结果、技能位置和冲突清单。
    """
    return _manage(workspace, "setup", agent, all_agents, dry_run)


def update(workspace: Workspace = Path("."), dry_run: bool = False) -> dict:
    """将工作区升级到正在使用的安装包版本，保留用户修改。

    Args:
        workspace: 已初始化的工作区。
        dry_run: 只预览升级计划。

    Returns:
        升级文件与本地冲突。
    """
    return _manage(workspace, "update", None, False, dry_run)


def repair(workspace: Workspace = Path("."), dry_run: bool = False) -> dict:
    """修复已登记的技能和工程经验。

    Args:
        workspace: 已初始化的工作区。
        dry_run: 只预览修复计划。

    Returns:
        修复路径和冲突清单。
    """
    return _manage(workspace, "repair", None, False, dry_run)


def uninstall(
    workspace: Workspace = Path("."), agent: Agents = None, dry_run: bool = False
) -> dict:
    """卸载指定客户端的受管内容，保留其他客户端共享的技能。

    Args:
        workspace: 工作区目录。
        agent: 客户端标识，省略时卸载所有已登记客户端。
        dry_run: 只预览待移除的文件。

    Returns:
        卸载计划和保留的客户端。
    """
    return _manage(workspace, "uninstall", agent, False, dry_run)


def list_agents(workspace: Workspace = Path(".")) -> dict:
    """列出可用 Agent、项目技能位置及检测结果。

    Args:
        workspace: 用于发现本地配置的工作区。

    Returns:
        客户端登记表和本机检测结果。
    """
    found = detect_agents(workspace)
    return {
        "agents": {
            key: {
                "name": agent.name,
                "skills": agent.skills,
                "detected": key in found,
            }
            for key, agent in AGENTS.items()
        }
    }


def status(workspace: Workspace = Path(".")) -> dict:
    """核对工作区版本、受管文件和客户端技能。

    Args:
        workspace: 待检查目录。

    Returns:
        安装版本、客户端、缺失或冲突路径和可发现的产品。
    """
    result = update(workspace, dry_run=True)
    if result["status"] == "missing":
        return result
    result["installed_version"] = _load(workspace.resolve())[1].version
    result["action"] = "status"
    result["products"] = [
        str(p.parent)
        for pattern in ("product.json", "products/*/product.json")
        for p in workspace.glob(pattern)
    ]
    if result["changes"] and not result["conflicts"]:
        result["status"] = "missing"
    return result


def skills_list(workspace: Workspace = Path(".")) -> dict:
    """列出内置技能和工作区已登记的技能目录。

    Args:
        workspace: 待检查目录。

    Returns:
        可安装的技能名称和各受管文件的实际状态。
    """
    root = workspace.resolve()
    _, state = _load(root)
    files = {}
    for name, record in state.files.items():
        if name.endswith("/SKILL.md"):
            data = _read(root, name)
            files[name] = (
                "missing"
                if data is None
                else "pass"
                if _hash(data) == record.digest
                else "modified"
            )
    return {
        "skills": sorted(p.parent.name for p in skill_root().glob("fabloom-*/SKILL.md")),
        "files": files,
    }
