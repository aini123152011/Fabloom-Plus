"""电气工况、逻辑电平和物理引脚的契约模型。"""

from typing import Annotated, Literal

from pydantic import Field, NonNegativeFloat, PositiveFloat

from ..core import Name, StrictModel

Direction = Literal["in", "out", "io"]
Endpoint = Annotated[str, Field(pattern=r"^[^.\s]+\.[^.\s]+$")]


class Capability(StrictModel):
    """按物理引脚定义的可用功能及启动要求。

    Attributes:
        symbol: KiCad 引脚名，省略自动附加的引脚号。
        evidence: 该器件的手册引脚表编号。
        functions: 允许的角色及方向，io 表示双向能力。
        gpio: 手册 GPIO 号，普通器件可省略。
        reserved: 保留或禁止连接的引脚，默认否。
        boot: 复位采样时需要的上拉或下拉，省略表示无此约束。
        resources: 角色到独占外设信号的映射，同控制器内不得冲突。
    """

    symbol: Name
    evidence: Name
    functions: dict[Name, Direction] = {}
    gpio: int | None = Field(default=None, ge=0)
    reserved: bool = False
    boot: Literal["up", "down"] | None = None
    resources: dict[Name, Name] = {}


class Supply(StrictModel):
    """供电脚的保证工作范围和应用边界。

    Attributes:
        pin: 原生电源脚。
        evidence: 供电范围参数编号。
        allowed_v: 手册推荐最小值、最大值，单位为伏。
        actual_v: 计入容差、纹波后的最小值、最大值，单位为伏。
    """

    pin: Endpoint
    evidence: Name
    allowed_v: tuple[float, float]
    actual_v: tuple[float, float]


class Logic(StrictModel):
    """单方向数字电平和驱动预算，双向接口分别填写两个方向。

    Attributes:
        driver: 驱动引脚。
        receiver: 接收引脚。
        evidence: 依次为输出、输入参数编号。
        voh_min_v: 保证的高电平下限，单位为伏。
        vol_max_v: 保证的低电平上限，单位为伏。
        vih_min_v: 输入高电平阈值，单位为伏。
        vil_max_v: 输入低电平阈值，单位为伏。
        drive_ma: 上述保证条件下的驱动能力，单位为毫安。
        load_ma: 整网最坏负载，单位为毫安。
    """

    driver: Endpoint
    receiver: Endpoint
    evidence: tuple[Name, Name]
    voh_min_v: float
    vol_max_v: float
    vih_min_v: float
    vil_max_v: float
    drive_ma: PositiveFloat
    load_ma: NonNegativeFloat


class Bias(StrictModel):
    """外部偏置电阻及其公差约束。

    Attributes:
        pin: 受控引脚。
        evidence: 对应的启动或接口要求。
        direction: 上拉 up 或下拉 down。
        rail: 偏置另一端所接的电源或地网。
        rail_v: 偏置电源电压，地为零伏。
        resistor: 原理图电阻位号。
        ohm: 应用允许的阻值闭区间，单位为欧姆。
        tolerance_pct: 电阻双向公差百分数。
        capacitance_pf: 选填总线最大电容，单位为皮法。
        rise_ns: 选填 30% 至 70% 最大上升时间，单位为纳秒。
        sink_ma: 选填最大可灌电流，单位为毫安。
    """

    pin: Endpoint
    evidence: Name
    direction: Literal["up", "down"]
    rail: Name
    rail_v: NonNegativeFloat
    resistor: Name
    ohm: tuple[PositiveFloat, PositiveFloat]
    tolerance_pct: float = Field(ge=0, lt=100)
    capacitance_pf: PositiveFloat | None = None
    rise_ns: PositiveFloat | None = None
    sink_ma: PositiveFloat | None = None


class Rating(StrictModel):
    """器件额定值和降额预算。

    Attributes:
        ref: 受检器件位号。
        evidence: 指定额定值的参数编号。
        unit: 物理量单位，例如 V、mA、W、℃。
        rating: 手册额定值。
        worst: 最坏工况的应力，与额定值同单位。
        utilization: 最大使用比例，默认为 1。
    """

    ref: Name
    evidence: Name
    unit: Name
    rating: PositiveFloat
    worst: NonNegativeFloat
    utilization: float = Field(default=1, gt=0, le=1)


class Regulator(StrictModel):
    """线性稳压器的持续和峰值工况。

    Attributes:
        ref: 稳压器位号。
        evidence: 热阻与最高结温的参数编号，依次填写。
        input_v: 最高持续输入电压，单位为伏。
        output_v: 最低输出电压，单位为伏。
        average_a: 平均输出电流，单位为安。
        peak_a: 峰值输出电流，单位为安。
        ambient_c: 最高环境温度，单位为摄氏度。
        theta_ja: 指定板条件下的结到环境热阻，单位为摄氏度每瓦。
        max_junction_c: 允许的结温上限，单位为摄氏度。
    """

    ref: Name
    evidence: tuple[Name, Name]
    input_v: PositiveFloat
    output_v: PositiveFloat
    average_a: NonNegativeFloat
    peak_a: PositiveFloat
    ambient_c: float
    theta_ja: PositiveFloat
    max_junction_c: float


class Clamp(StrictModel):
    """保护件钳位和受保护器件绝对最大值的配合。

    Attributes:
        protector: 保护件信号脚。
        protected: 受保护引脚。
        evidence: 钳位值和绝对最大值的参数编号。
        clamp_v: 指定脉冲下的钳位电压，单位为伏。
        absolute_v: 被保护引脚的绝对最大电压，单位为伏。
        typical: 仅有典型值时须通过样板复核，默认为真。
    """

    protector: Endpoint
    protected: Endpoint
    evidence: tuple[Name, Name]
    clamp_v: PositiveFloat
    absolute_v: PositiveFloat
    typical: bool = True


class Electrical(StrictModel):
    """与原生网表交叉核对的工程约束，各组默认留空。

    Attributes:
        pinmux: 物理脚到功能矩阵的映射。
        supplies: 供电检查。
        logic: 数字接口预算。
        bias: 上下拉与启动状态。
        ratings: 器件额定值和降额。
        regulators: 稳压器功耗与结温。
        clamps: 过压保护配合。
    """

    pinmux: dict[Endpoint, Capability] = {}
    supplies: list[Supply] = []
    logic: list[Logic] = []
    bias: list[Bias] = []
    ratings: list[Rating] = []
    regulators: list[Regulator] = []
    clamps: list[Clamp] = []
