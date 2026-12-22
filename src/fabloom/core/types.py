"""共享坐标、名称与严格校验模型。"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Point = tuple[float, float]
Name = Annotated[str, Field(min_length=1)]


class StrictModel(BaseModel):
    """统一拒绝未知字段和非有限数值，避免拼写错误静默改变电路。"""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)
