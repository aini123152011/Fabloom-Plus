"""按统一的输入端工况计算方案初筛阶段的电流、功耗和尺寸余量。"""

from decimal import Decimal
from typing import Annotated

from pydantic import Field, model_validator

from ..core import StrictModel

Positive = Annotated[Decimal, Field(gt=0)]


class Limits(StrictModel):
    """同一产品下各候选路线共用的工程边界，省略表示尚待确认。

    Attributes:
        supply_v: 输入端标称电压，单位 V。
        peak_ma: 供电端允许的峰值电流，单位 mA。
        power_mw: 输入端的平均功耗上限，单位 mW。
        width_mm: 可用板宽上限，单位 mm。
        height_mm: 可用板高上限，单位 mm。
    """

    supply_v: Positive | None = None
    peak_ma: Positive | None = None
    power_mw: Positive | None = None
    width_mm: Positive | None = None
    height_mm: Positive | None = None


class Demand(StrictModel):
    """候选路线在同一工况下的估计值，未知项留空。

    Attributes:
        input_v: 可接受的输入电压闭区间，单位 V。
        peak_ma: 输入端最大电流，单位 mA。
        average_ma: 输入端平均电流，单位 mA。
        width_mm: 板框所需宽度，单位 mm。
        height_mm: 板框所需高度，单位 mm。
    """

    input_v: tuple[Positive, Positive] | None = None
    peak_ma: Positive | None = None
    average_ma: Positive | None = None
    width_mm: Positive | None = None
    height_mm: Positive | None = None

    @model_validator(mode="after")
    def check_range(self) -> "Demand":
        """核对电压边界与电流定义。

        Returns:
            范围有效的工况。

        Raises:
            ValueError: 电压区间倒置或平均电流大于峰值。
        """
        if self.input_v and self.input_v[0] > self.input_v[1]:
            raise ValueError("输入电压下限超过上限。")
        if self.average_ma and self.peak_ma and self.average_ma > self.peak_ma:
            raise ValueError("输入端平均电流超过峰值。")
        return self


def engineering_margins(limits: Limits, demand: Demand) -> dict:
    """计算已声明约束的余量，缺数据时保留待核项。

    Args:
        limits: 可用电源、功率和机械空间。
        demand: 候选路线的输入端需求。

    Returns:
        功耗、各维度余量、硬冲突和缺失的计算输入。
    """
    missing = []
    margins = {}
    power = None
    if limits.supply_v is not None:
        if demand.average_ma is not None:
            power = limits.supply_v * demand.average_ma
        if demand.input_v is None:
            missing.append("允许输入电压范围")
        else:
            low, high = demand.input_v
            margins["supply_v"] = min(limits.supply_v - low, high - limits.supply_v)
    elif demand.input_v or limits.power_mw:
        missing.append("供电电压")
    labels = {
        "supply_v": "供电电压",
        "peak_ma": "峰值电流",
        "power_mw": "平均功耗",
        "width_mm": "板宽",
        "height_mm": "板高",
    }
    for key, limit, value in (
        ("peak_ma", limits.peak_ma, demand.peak_ma),
        ("power_mw", limits.power_mw, power),
        ("width_mm", limits.width_mm, demand.width_mm),
        ("height_mm", limits.height_mm, demand.height_mm),
    ):
        if limit is None:
            continue
        if value is None:
            missing.append(labels[key])
        else:
            margins[key] = limit - value
    return {
        "power_mw": str(power) if power is not None else None,
        "margins": {key: str(margin) for key, margin in margins.items()},
        "issues": [f"{labels[key]}超出允许范围。" for key, value in margins.items() if value < 0],
        "missing": missing,
    }
