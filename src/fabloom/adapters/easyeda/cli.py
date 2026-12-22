"""通过嘉立创 EDA 专业版官方 CLI 操作指定的编辑器会话。"""

import json
import shutil
import subprocess

from .netlist import INSTALL


def invoke(session: str, source: str, timeout: int = 60) -> dict:
    """在显式指定的会话中运行编辑器脚本，检查传输和业务两级结果。

    Args:
        session: 官方 CLI 打开的会话编号。
        source: 使用 eda 命名空间的异步函数体，应在操作失败时抛错。
        timeout: 等待编辑器的秒数，默认一分钟。

    Returns:
        脚本返回的对象，包括业务状态。

    Raises:
        ValueError: 参数无效、宿主异常、超时或脚本没有返回明确的状态。
    """
    cli = shutil.which("lceda-pro")
    if not cli:
        raise ValueError(INSTALL)
    if not session.strip() or not source.strip() or not 1 <= timeout <= 86400:
        raise ValueError("请指定会话、脚本和有效的超时秒数。")
    args = [
        cli,
        "invoke",
        "--session",
        session,
        "--timeout",
        str(timeout * 1000),
        "--code-file",
        "-",
    ]
    try:
        result = subprocess.run(
            args, input=source.encode(), capture_output=True, timeout=timeout + 10
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("CLI 超时，编辑器可能仍在执行，请核对会话后再操作。") from exc
    try:
        response = json.loads(result.stdout)
    except ValueError as exc:
        raise ValueError(f"CLI 返回异常，{result.stderr.decode(errors='replace')[:500]}") from exc
    if not isinstance(response, dict):
        raise ValueError("编辑器返回格式异常。")
    if result.returncode or response.get("ok") is not True:
        raise ValueError(f"嘉立创 EDA 执行失败，{response.get('error')}")
    value = response.get("value")
    if not isinstance(value, dict) or value.get("status") not in (
        "pass",
        "fail",
        "manual_review",
        "missing",
        "error",
    ):
        raise ValueError("脚本必须显式返回含 status 的核验结果。")
    return value
