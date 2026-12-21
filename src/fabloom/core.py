"""跨模块共享的基础数据模型、文件指纹、工程目录常量与原理图几何工具。"""

import math
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

Point = tuple[float, float]
Name = Annotated[str, Field(min_length=1)]

MIL_TO_MM = 0.0254
EASYEDA_SCH_UNIT_MM = 0.254

# 纳入版本指纹和报告防覆盖检查的产品输入子目录。
PRODUCT_INPUT_DIRS: tuple[str, ...] = (
    "contracts",
    "production",
    "firmware",
    "software",
    "enclosure",
    "simulation",
    "easyeda",
)


class StrictModel(BaseModel):
    """统一拒绝未知字段和非有限数值，避免拼写错误静默改变电路。"""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


def digest(path: Path) -> str:
    """计算磁盘证据的 SHA-256 指纹。

    Args:
        path: 原生或证据文件路径。

    Returns:
        文件原始字节的 SHA-256 十六进制摘要。
    """
    return sha256(path.read_bytes()).hexdigest()


def closed_box(
    points: list[tuple[float, float]], min_width_mm: float = 25.0, min_height_mm: float = 18.0
) -> list[float] | None:
    """从闭合折线顶点提取满足最小分区尺寸的外接矩形边界。

    Args:
        points: 毫米制折线顶点列表。
        min_width_mm: 视作分区框的最小宽度，默认 25 毫米。
        min_height_mm: 视作分区框的最小高度，默认 18 毫米。

    Returns:
        外接矩形边界 [x1, y1, x2, y2]，尺寸不足或顶点数不够时返回空值。
    """
    if len(points) < 4:
        return None
    xs = [pt[0] for pt in points]
    ys = [pt[1] for pt in points]
    x1, x2 = min(xs), max(xs)
    y1, y2 = min(ys), max(ys)
    if x2 - x1 < min_width_mm or y2 - y1 < min_height_mm:
        return None
    return [round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)]


def segment_dividers(
    points: list[tuple[float, float]], style: str, min_length_mm: float = 30.0
) -> list[dict[str, Any]]:
    """从折线或线段端点提取达到最小长度要求的原理图模块分隔线。

    Args:
        points: 毫米制有序顶点列表。
        style: 线型标识，如 dashed 或 solid。
        min_length_mm: 认定为模块分隔线的最小线段长度，默认 30 毫米。

    Returns:
        包含起终点、长度、方向和线型的分隔线字典列表。
    """
    dividers: list[dict[str, Any]] = []
    for start_pt, end_pt in zip(points, points[1:], strict=False):
        length = math.hypot(end_pt[0] - start_pt[0], end_pt[1] - start_pt[1])
        if length < min_length_mm:
            continue
        dx = abs(end_pt[0] - start_pt[0])
        dy = abs(end_pt[1] - start_pt[1])
        orientation = "horizontal" if dy <= 1e-3 else ("vertical" if dx <= 1e-3 else "diagonal")
        dividers.append(
            {
                "start": [round(start_pt[0], 3), round(start_pt[1], 3)],
                "end": [round(end_pt[0], 3), round(end_pt[1], 3)],
                "length_mm": round(length, 3),
                "orientation": orientation,
                "style": style,
            }
        )
    return dividers
