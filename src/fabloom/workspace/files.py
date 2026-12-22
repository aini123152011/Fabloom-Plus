"""工作区内的路径检查、原子替换和写入失败时的回滚。"""

import os
import stat
import tempfile
from pathlib import Path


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
