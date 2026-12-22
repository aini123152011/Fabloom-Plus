"""按网络和焊盘定义的板级约束模型。"""

from typing import Literal

from pydantic import Field, NonNegativeFloat, PositiveFloat

from ..core import Name, StrictModel
from .electrical import Endpoint


class PowerTrace(StrictModel):
    """载流与压降设计输入。

    Attributes:
        net: 实际电源网络名。
        evidence: 负载电流或电压预算的参数编号。
        current_a: 最大持续电流，单位为安。
        copper_um: 成品最薄铜厚，单位为微米。
        rise_c: 允许温升，单位为摄氏度。
        ambient_c: 最高环境温度，单位为摄氏度。
        drop_mv: 单程允许压降，单位为毫伏。
        length_mm: 可选设计长度下限，单位为毫米，取与实布长度的较大值。
    """

    net: Name
    evidence: Name
    current_a: PositiveFloat
    copper_um: PositiveFloat
    rise_c: PositiveFloat
    ambient_c: float = Field(ge=-100, le=200)
    drop_mv: PositiveFloat
    length_mm: PositiveFloat | None = None


class Signal(StrictModel):
    """外层微带线的近似时延与阻抗预算。

    Attributes:
        net: 信号网名。
        evidence: 接口要求的参数编号。
        height_mm: 到参考面的介质厚度，单位为毫米。
        er: 介质相对介电常数。
        impedance_ohm: 单端目标阻抗上下限，单位为欧姆。
        delay_ps: 最大单程时延，单位为皮秒。
        match_net: 可选等长配对网名。
        skew_mm: 配对最大长度差，单位为毫米。
    """

    net: Name
    evidence: Name
    height_mm: PositiveFloat
    er: float = Field(gt=1)
    impedance_ohm: tuple[PositiveFloat, PositiveFloat]
    delay_ps: PositiveFloat
    match_net: Name | None = None
    skew_mm: NonNegativeFloat | None = None


class ReturnPath(StrictModel):
    """参考平面连续性要求。

    Attributes:
        net: 走线网络。
        evidence: 回流或布局要求的参数编号。
        layer: 走线所在铜层。
        plane: 参考铜层。
        reference: 参考网络，默认 GND。
    """

    net: Name
    evidence: Name
    layer: Name
    plane: Name
    reference: Name = "GND"


class Separation(StrictModel):
    """同层敏感线和干扰源的边缘间距筛查。

    Attributes:
        victim: 敏感网名。
        aggressor: 干扰网名。
        evidence: 隔离要求的参数编号。
        clearance_mm: 最小铜边间距，单位为毫米。
    """

    victim: Name
    aggressor: Name
    evidence: Name
    clearance_mm: PositiveFloat


class Placement(StrictModel):
    """ESD、晶振或敏感器件的焊盘中心距离要求。

    Attributes:
        kind: 接口保护、晶振或敏感器件隔离。
        pins: 两端实际焊盘，依次为接口与保护件、芯片与晶振或敏感端与干扰源。
        evidence: 布局要求的参数编号。
        distance_mm: 前两种为最大距离，隔离为最小距离，单位为毫米。
    """

    kind: Literal["esd", "crystal", "isolation"]
    pins: tuple[Endpoint, Endpoint]
    evidence: Name
    distance_mm: PositiveFloat


class Pdn(StrictModel):
    """电源分配网络的阶跃负载预算。

    Attributes:
        net: 供电网名。
        evidence: 负载或允许波动的参数编号。
        step_a: 负载阶跃幅度，单位为安。
        duration_us: 电源环路响应前的保持时间，单位为微秒。
        capacitance_uf: 偏压和容差后的有效电容，单位为微法。
        esr_mohm: 等效串联电阻，单位为毫欧。
        ripple_mv: 允许电压变化量，单位为毫伏。
    """

    net: Name
    evidence: Name
    step_a: PositiveFloat
    duration_us: PositiveFloat
    capacitance_uf: PositiveFloat
    esr_mohm: NonNegativeFloat
    ripple_mv: PositiveFloat


class Routing(StrictModel):
    """按网络声明的板级检查，各组默认留空。

    Attributes:
        power: 电源线宽和压降。
        signals: 微带线阻抗、时延和等长。
        returns: 参考平面与走线投影。
        separation: 串扰间距筛查。
        placement: 保护、晶振和敏感器件布局。
        pdn: 电源分配网络阶跃预算。
    """

    power: list[PowerTrace] = []
    signals: list[Signal] = []
    returns: list[ReturnPath] = []
    separation: list[Separation] = []
    placement: list[Placement] = []
    pdn: list[Pdn] = []
