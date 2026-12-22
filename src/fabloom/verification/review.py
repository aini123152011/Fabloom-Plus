"""在同一次原生回读上编排契约、连通性和布局检查。"""

from pathlib import Path
from typing import Any

from ..rules.constraints import Scope
from .inputs import review_inputs
from .layout import evaluate_layout
from .validation import compare_connectivity, validate_inputs


def check_constraints(project: Path, scope: Scope = "all") -> dict[str, Any]:
    """核对原厂证据、引脚矩阵、电气预算与板级约束。

    Args:
        project: 产品目录。
        scope: 默认 all 检查所有已声明项目，可限定 electrical 或 routing。

    Returns:
        引文、实布数据、计算裕量和待复核项，未定义约束时返回 missing。
    """
    with review_inputs(project, routing=scope != "electrical") as inputs:
        return inputs.evaluate(scope)


def review_design(project: Path) -> tuple[dict, dict]:
    """共享一次保存后的采集和证据核验，供改版、制造及整机验收使用。

    Args:
        project: 产品目录，每次写入后须重新调用。

    Returns:
        本轮原生回读与契约、连通性、布局报告。

    Raises:
        ValueError: 同轮检查期间工程或手册发生变化。
    """
    with review_inputs(project) as inputs:
        design = inputs.design
        checks = {
            "contracts": validate_inputs(inputs),
            "connectivity": compare_connectivity(design),
            "layout": evaluate_layout(inputs),
        }
        return design, checks
