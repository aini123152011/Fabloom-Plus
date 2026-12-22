"""工程和工作区共用的文件写入、目录发布和单写入者锁。"""

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import file_digest
from pathlib import Path


def write_json(path: Path, data: dict) -> None:
    """独占创建可追踪的 UTF-8 JSON 文件。

    Args:
        path: 待写文件，父目录必须存在。
        data: 可序列化的数据。

    Raises:
        FileExistsError: 同名文件已经存在。
    """
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text + "\n")


def publish_directory(stage: Path, destination: Path) -> None:
    """在同一文件系统内发布暂存目录，短暂等待 Windows 释放文件句柄。

    Args:
        stage: 当前写入者生成并已验证的目录。
        destination: 发布目标，必须尚未被占用。

    Raises:
        FileExistsError: 发布期间其他写入者已经创建了目标。
        OSError: 目录无法重命名或 Windows 文件占用持续存在。
    """
    for delay in (0, 0.05, 0.1, 0.2, 0.4):
        if delay:
            time.sleep(delay)
        if destination.exists():
            raise FileExistsError(f"发布目标已存在 {destination}")
        try:
            stage.rename(destination)
            return
        except PermissionError as exc:
            # Windows 在关闭新文件后仍可能短时拒绝移动其父目录。
            if getattr(exc, "winerror", None) not in (5, 32, 33) or delay == 0.4:
                raise


@contextmanager
def writer(root: Path, *, hardware: bool = True) -> Iterator[None]:
    """在一次受控写入期间独占工程，尊重 KiCad 编辑器锁。

    Args:
        root: 产品根目录。
        hardware: 默认检查原生编辑器锁，仅更新任务资料时可关闭此检查。

    Yields:
        可进行写入的独占时间段。

    Raises:
        ValueError: 当前工程已有写入者。
    """
    lock = root / ".fabloom.lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as exc:
        raise ValueError(f"工程已有写入锁 {lock}") from exc
    try:
        if hardware and any((root / "hardware").glob("*.lck")):
            raise ValueError("KiCad 正在编辑该工程，请先保存并关闭文档。")
        yield
    finally:
        lock.unlink(missing_ok=True)


def digest(path: Path) -> str:
    """计算磁盘证据的 SHA-256 指纹。

    Args:
        path: 原生或证据文件路径。

    Returns:
        文件原始字节的 SHA-256 十六进制摘要。
    """
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def local_file(root: Path, name: str) -> Path:
    """限定证据文件必须位于指定目录树内。

    Args:
        root: 产品或实测资料目录。
        name: 目录内的相对文件名。

    Returns:
        解析符号链接后的真实路径。

    Raises:
        ValueError: 使用绝对路径或越出指定目录。
    """
    target = (root / name).resolve()
    if Path(name).is_absolute() or not target.is_relative_to(root.resolve()):
        raise ValueError(f"证据路径超出目录 {name}")
    return target
