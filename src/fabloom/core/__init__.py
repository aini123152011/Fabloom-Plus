"""通用类型、单位、文件指纹、几何运算和状态。"""

from .errors import combined_status
from .geometry import closed_box, segment_dividers
from .storage import digest
from .types import Name, Point, StrictModel
from .units import EASYEDA_SCH_UNIT_MM, MIL_TO_MM

__all__ = [
    "EASYEDA_SCH_UNIT_MM",
    "MIL_TO_MM",
    "Name",
    "Point",
    "StrictModel",
    "closed_box",
    "combined_status",
    "digest",
    "segment_dividers",
]
