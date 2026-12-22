"""工程状态汇总与输入错误诊断。"""

from typing import Any

from pydantic import ValidationError


class InactiveModule(ValueError):
    """阶段所需的模块尚未启用或超出本轮范围。"""


def combined_status(states: set[str]) -> str:
    """按工程检查的严重程度合并各项判定。

    Args:
        states: 各项检查的原始状态，已签认的待核项由调用方排除。

    Returns:
        按运行错误、违例、缺证、待核的优先级返回状态，全部通过时返回 pass。
    """
    for status in ("error", "fail", "missing", "manual_review"):
        if status in states:
            return status
    return "pass"


def validation_error(exc: ValidationError) -> dict[str, Any]:
    """将输入校验错误转为可供命令行输出的字段诊断。

    Args:
        exc: 严格模型校验输入时抛出的错误。

    Returns:
        包含字段位置、错误类型和中文原因的结构化结果。
    """
    return {
        "status": "error",
        "message": "输入数据校验失败",
        "issues": [
            {
                "field": error["loc"],
                "type": error["type"],
                "reason": str(error.get("ctx", {}).get("error", "字段类型或取值无效")),
            }
            for error in exc.errors()
        ],
    }
