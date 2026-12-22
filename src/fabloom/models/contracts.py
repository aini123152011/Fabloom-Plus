"""跨端物理引脚、手册和工程约束的输入模型。"""

from pydantic import Field

from ..core import Name, StrictModel
from .documents import Citation, Document
from .electrical import Direction, Electrical
from .routing import Routing


class Pin(StrictModel):
    """固件和原理图约定的一个引脚。

    Attributes:
        pin: 位号和引脚号，以点分隔。
        net: 原理图导出的完整网名。
        voltage_v: 约定的电平上限，单位为伏。
        role: 网络用途，晶振填写 crystal_clock，整网电源主干填写 power_trunk。
        gpio: 控制器的 GPIO 编号，非控制器端点留空。
        direction: 声明引脚矩阵时指定实际方向，输入 in、输出 out 或双向 io。
        bypass_pin: 同网去耦电容电源端的位号和焊盘号，省略时不检查距离。
        max_distance_mm: 去耦焊盘中心到电源脚中心的上限，默认 3 毫米。
    """

    pin: str = Field(pattern=r"^[^.\s]+\.[^.\s]+$")
    net: Name
    voltage_v: float = Field(ge=0)
    role: Name = "signal"
    gpio: int | None = Field(default=None, ge=0)
    direction: Direction | None = None
    bypass_pin: str | None = Field(default=None, pattern=r"^[^.\s]+\.[^.\s]+$")
    max_distance_mm: float = Field(default=3.0, gt=0)


class PinMap(StrictModel):
    """引脚契约。

    Attributes:
        pins: 需要跨端约束的引脚列表。
    """

    pins: list[Pin]


class Constraints(StrictModel):
    """可选的手册与工程约束文件。

    Attributes:
        documents: 位号到厂商文档的映射。
        citations: 参数编号到版本内引文的映射。
        electrical: 可选的原理图约束。
        routing: 可选的板级约束。
    """

    documents: dict[Name, Document] = {}
    citations: dict[Name, Citation] = {}
    electrical: Electrical | None = None
    routing: Routing | None = None
