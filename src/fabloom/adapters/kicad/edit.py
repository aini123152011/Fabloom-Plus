"""以 KiCad 自带的 Python 调用板图工作进程。"""

import json
import os
import subprocess
from pathlib import Path

from . import executable


def edit_board(board: Path, payload: dict) -> dict:
    """由 KiCad 自带的 Python 在候选目录中写入和重载 PCB。

    Args:
        board: 候选板绝对路径。
        payload: 已求解的布局计划及重试策略。

    Returns:
        回读位置以及自动修正的走线段数。

    Raises:
        ValueError: 缺少原生解释器、写入失败或超时。
    """
    python = Path(os.getenv("KICAD_PYTHON", str(executable().with_name("python.exe"))))
    if not python.is_file():
        raise ValueError("请将 KICAD_PYTHON 指向包含 pcbnew 的解释器。")
    worker = Path(__file__).with_name("pcb_worker.py")
    try:
        result = subprocess.run(
            [python, "-X", "utf8", worker, board],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            encoding="utf8",
            errors="replace",
            timeout=120,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("KiCad 写入候选板超时。") from exc
    if result.returncode:
        raise ValueError(f"KiCad 写入失败，{result.stderr.strip().splitlines()[-1:]}")
    return json.loads(result.stdout)
