"""定义 KiCad 单页绘图计划并核对预期引脚和接线约束。"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Point = tuple[float, float]
Name = Annotated[str, Field(min_length=1)]


class StrictModel(BaseModel):
    """统一拒绝未知字段和非有限数值，避免拼写错误静默改变电路。"""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Part(StrictModel):
    """单个原理图符号的放置要求。

    Attributes:
        reference: 唯一位号，电源符号用井号前缀。
        symbol: KiCad 库名和符号名，以冒号分隔。
        value: 显示值，如电阻的阻值。
        footprint: 对应的完整封装库标识。
        at: 图纸上符号原点的横纵坐标，单位为毫米。
        angle: 逆时针旋转的角度，单位为度。
        fields: 位号和数值的绝对位置，单位为毫米，优先于自动排版。
        properties: 隐藏的采购属性，保存后由原生网表回读。
    """

    reference: str = Field(pattern=r"^#?[A-Za-z]+[0-9]+$")
    symbol: str = Field(pattern=r"^[^:]+:[^:]+$")
    value: Name
    footprint: str = ""
    at: Point
    angle: Literal[0, 90, 180, 270] = 0
    fields: dict[Literal["Reference", "Value"], Point] = {}
    properties: dict[Literal["MPN", "LCSC", "Manufacturer"], Name] = {}


class Note(StrictModel):
    """原理图自由文本。

    Attributes:
        text: 工程说明或电气约束。
        at: 起点的横纵坐标，单位为毫米。
        size: 字高，单位为毫米。
        bold: 是否加粗显示。
    """

    text: Name
    at: Point
    size: float = Field(default=1.27, gt=0)
    bold: bool = False


class Drawing(StrictModel):
    """单页绘图计划和独立验收网表。

    Attributes:
        paper: 横向纸张规格。
        parts: 依次放置的符号。
        wires: 导线路径，每个节点使用位号.引脚号或毫米坐标。
        labels: 局部网络标签及一个或多个毫米坐标。
        stacked: 重叠引脚到同一符号上已接线引脚的映射。
        no_connect: 有意悬空的引脚，由 KiCad 写入未连接标记。
        notes: 图纸上的说明文字。
        nets: KiCad 导出网名到实体引脚列表的映射，局部网名保留斜杠。
    """

    paper: Literal["A5", "A4", "A3"] = "A4"
    parts: list[Part] = Field(min_length=1)
    wires: list[Annotated[list[Name | Point], Field(min_length=2)]] = Field(min_length=1)
    labels: dict[Name, Point | Annotated[list[Point], Field(min_length=1)]] = {}
    stacked: dict[Name, Name] = {}
    no_connect: list[Name] = []
    notes: list[Note] = []
    nets: dict[Name, Annotated[list[Name], Field(min_length=2)]] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_pins(self) -> Self:
        """在启动编辑器之前检查位号和引脚归属。

        Returns:
            通过一致性检查的计划。

        Raises:
            ValueError: 存在重复位号、冲突引脚或缺少接线的预期节点。
        """
        refs = {part.reference for part in self.parts}
        if len(refs) != len(self.parts):
            raise ValueError("器件位号重复")
        wired = {p for wire in self.wires for p in wire if isinstance(p, str)}
        if len(set(self.no_connect)) != len(self.no_connect):
            raise ValueError("悬空引脚重复")
        for pin in self.no_connect:
            ref, _, number = pin.partition(".")
            if ref not in refs or not number or pin in wired or pin in self.stacked:
                raise ValueError(f"悬空引脚未知或已有连线 {pin}")
        for pin, target in self.stacked.items():
            if (
                pin in wired
                or target not in wired
                or pin.partition(".")[0] != target.partition(".")[0]
            ):
                raise ValueError(f"重叠引脚应指向同一器件的已接线引脚 {pin}")
        wired.update(self.stacked)
        pins: set[str] = set()
        for endpoints in self.nets.values():
            for pin in endpoints:
                if pin in self.stacked and self.stacked[pin] not in endpoints:
                    raise ValueError(f"重叠引脚的网络不一致 {pin}")
                if pin in pins or pin.startswith("#") or pin not in wired:
                    raise ValueError(f"预期网表中引脚重复、虚拟或缺少接线 {pin}")
                pins.add(pin)
        for pin in wired:
            ref, _, number = pin.partition(".")
            if not number or ref not in refs or (not ref.startswith("#") and pin not in pins):
                raise ValueError(f"未知或未声明网络的引脚 {pin}")
        return self
