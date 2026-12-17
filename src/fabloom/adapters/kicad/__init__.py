"""KiCad 10 原生操作。"""

import os
import shutil
import subprocess
from pathlib import Path

INSTALL = "请从 https://www.kicad.org/download/ 安装 KiCad 10，配置 PATH 或 KICAD_CLI。"


def executable() -> Path:
    """查找本机 KiCad 命令行程序。

    Returns:
        可执行文件的绝对路径，优先采用 KICAD_CLI 指定的版本。

    Raises:
        ValueError: 系统没有可用的 KiCad 命令行程序。
    """
    cli = shutil.which(os.environ.get("KICAD_CLI", "kicad-cli"))
    if not cli:
        raise ValueError(f"找不到 kicad-cli。{INSTALL}")
    return Path(cli).resolve()


def run(*args: str | Path) -> str:
    """启动独立 KiCad 进程读取磁盘上的工程。

    Args:
        *args: 子命令、选项和文件路径，每个参数独立传递。

    Returns:
        去除首尾空白后的 UTF-8 标准输出。

    Raises:
        ValueError: 工具缺失、执行失败或运行超过 120 秒。
    """
    try:
        process = subprocess.run(
            [executable(), *args],
            capture_output=True,
            timeout=120,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"KiCad 操作超时 {args[:2]}") from exc
    if process.returncode:
        raise ValueError(
            f"KiCad 执行失败 ({process.returncode}) {process.stderr or process.stdout}"
        )
    return process.stdout.strip()
