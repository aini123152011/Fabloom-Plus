"""按最近工作区隔离共享资料，并用内容摘要保护版本记录。"""

import json
from hashlib import sha256
from pathlib import Path

from ..core import StrictModel
from .files import _commit, _read
from .manager import MANIFEST

MODULES = ".fabloom/modules"
LESSONS = ".fabloom/learned"


def library_root(project: Path, workspace: Path | None = None) -> Path | None:
    """选择最近的工作区，避免嵌套工作区互相引用。

    Args:
        project: 工程或查询起点。
        workspace: 首次共享时可显式指定已有的上级目录。

    Returns:
        最近的安装或资料目录所属工作区，尚未建立时为空。

    Raises:
        ValueError: 指定的工作区不包含此产品或跨越已有工作区边界。
    """
    start = project.resolve()
    requested = workspace.resolve() if workspace else None
    for root in (start, *start.parents):
        if (
            root == requested
            or (root / MANIFEST).is_file()
            or any((root / folder).is_dir() for folder in (LESSONS, MODULES))
        ):
            if requested and root != requested:
                break
            return root
    if requested:
        raise ValueError("请选择包含当前工程的最近工作区。")
    return None


def record_digest(data: dict) -> str:
    """计算与 JSON 键序和缩进无关的内容摘要。

    Args:
        data: 已通过校验的 JSON 对象。

    Returns:
        SHA-256 十六进制字符串。
    """
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def load_record[T: StrictModel](root: Path, path: str, model: type[T]) -> T:
    """核对资料结构和内容指纹。

    Args:
        root: 工程或工作区根目录。
        path: 目录内的相对路径。
        model: 预期的记录类型。

    Returns:
        摘要一致的记录。

    Raises:
        ValueError: 记录缺失、格式损坏或内容被改动。
    """
    raw = _read(root, path)
    if raw is None:
        raise ValueError(f"找不到记录 {path}。")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("record"), dict):
        raise ValueError(f"记录格式无效 {path}。")
    item = model.model_validate(data["record"])
    if data.get("digest") != record_digest(item.model_dump(mode="json")):
        raise ValueError(f"证据摘要不符 {path}。")
    return item


def save_record(root: Path, path: str, item: StrictModel, previous: bytes | None) -> None:
    """在持有写锁的目录内原子发布单条记录。

    Args:
        root: 工程或工作区根目录。
        path: 经过核对的相对路径。
        item: 本次发布的记录。
        previous: 更新前的原始内容，新增时为空。
    """
    data = item.model_dump(mode="json")
    payload = {"record": data, "digest": record_digest(data)}
    content = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    _commit(root, {path: (previous, content.encode())})
