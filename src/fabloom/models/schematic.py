"""定义 KiCad 单页绘图计划并核对预期引脚和接线约束。"""

from __future__ import annotations

from typing import Annotated, Literal, NotRequired, Self, TypedDict

from pydantic import Field, model_validator

from ..core import Name, Point, StrictModel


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


class Zone(StrictModel):
    """原理图功能分区框，用于划定模块边界并配合标题说明。

    Attributes:
        name: 分区唯一标识，用于计划核验与按区裁图。
        title: 分区左上角标题，如主控与下载、电源路径。
        subtitle: 可选的关键供电、总线或地址摘要。
        bounds: 左上角和右下角的毫米坐标，依次为 x1、y1、x2、y2。
        style: 边框线型，默认使用虚线区分功能模块。
        refs: 可选的归属位号列表，声明后校验器件落框且不跨区重复。
    """

    name: Name
    title: Name
    subtitle: str = ""
    bounds: tuple[float, float, float, float]
    style: Literal["dashed", "solid"] = "dashed"
    refs: list[Name] = []

    @model_validator(mode="after")
    def validate_bounds(self) -> Self:
        """确认分区框具有正宽度与正高度。

        Returns:
            通过边界校验的分区定义。

        Raises:
            ValueError: 坐标反转或退化为零面积。
        """
        x1, y1, x2, y2 = self.bounds
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"分区 {self.name} 边界无效，要求 x2 > x1 且 y2 > y1。")
        return self


class Divider(StrictModel):
    """原理图模块分隔线，用于切分主功能区域。

    Attributes:
        start: 起点毫米坐标。
        end: 终点毫米坐标。
        style: 线条样式，默认使用虚线。
    """

    start: Point
    end: Point
    style: Literal["dashed", "solid"] = "dashed"

    @model_validator(mode="after")
    def validate_span(self) -> Self:
        """拒绝零长度分隔线。

        Returns:
            通过校验的分隔线。

        Raises:
            ValueError: 起点和终点重合。
        """
        if self.start == self.end:
            raise ValueError("分隔线的起点与终点不能重合。")
        return self


class TitleBlock(StrictModel):
    """原理图图框标题栏与版本元数据。

    Attributes:
        title: 图纸或产品名称。
        rev: 图纸版本号，应与 product.json 的 version 保持一致。
        date: 制图或修订日期，如 2026-12-21。
        company: 公司、实验室或项目组名称。
        author: 绘制人。
        reviewer: 审核人。
    """

    title: Name
    rev: Name
    date: str = ""
    company: str = ""
    author: str = ""
    reviewer: str = ""


class Drawing(StrictModel):
    """单页绘图计划和独立验收网表。

    Attributes:
        paper: 横向纸张规格。
        title_block: 可选的图纸标题栏与版本信息。
        parts: 依次放置的符号。
        wires: 导线路径，每个节点使用位号.引脚号或毫米坐标。
        labels: 局部网络标签及一个或多个毫米坐标。
        stacked: 重叠引脚到同一符号上已接线引脚的映射。
        no_connect: 有意悬空的引脚，由 KiCad 写入未连接标记。
        notes: 图纸上的说明文字。
        zones: 图纸上的功能分区框，用于约束模块边界和标题。
        dividers: 图纸上的模块分隔线。
        nets: KiCad 导出网名到实体引脚列表的映射，局部网名保留斜杠。
    """

    paper: Literal["A5", "A4", "A3"] = "A4"
    title_block: TitleBlock | None = None
    parts: list[Part] = Field(min_length=1)
    wires: list[Annotated[list[Name | Point], Field(min_length=2)]] = Field(min_length=1)
    labels: dict[Name, Point | Annotated[list[Point], Field(min_length=1)]] = {}
    stacked: dict[Name, Name] = {}
    no_connect: list[Name] = []
    notes: list[Note] = []
    zones: list[Zone] = []
    dividers: list[Divider] = []
    nets: dict[Name, Annotated[list[Name], Field(min_length=2)]] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_pins(self) -> Self:
        """在启动编辑器之前检查位号、引脚归属和分区边界。

        Returns:
            通过一致性检查的计划。

        Raises:
            ValueError: 存在重复位号、冲突引脚、缺少接线或分区重叠越界。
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
        positions = {part.reference: part.at for part in self.parts}
        zone_names: set[str] = set()
        assigned: set[str] = set()
        for index, zone in enumerate(self.zones):
            if zone.name in zone_names:
                raise ValueError(f"分区名称重复 {zone.name}")
            zone_names.add(zone.name)
            ax1, ay1, ax2, ay2 = zone.bounds
            for other in self.zones[index + 1 :]:
                bx1, by1, bx2, by2 = other.bounds
                if min(ax2, bx2) - max(ax1, bx1) > 1e-6 and min(ay2, by2) - max(ay1, by1) > 1e-6:
                    raise ValueError(f"分区 {zone.name} 与 {other.name} 边界重叠")
            for ref in zone.refs:
                if ref not in positions:
                    raise ValueError(f"分区 {zone.name} 引用了未知位号 {ref}")
                if ref in assigned:
                    raise ValueError(f"位号 {ref} 归属了多个分区")
                assigned.add(ref)
                px, py = positions[ref]
                if not (ax1 - 1e-6 <= px <= ax2 + 1e-6 and ay1 - 1e-6 <= py <= ay2 + 1e-6):
                    raise ValueError(f"位号 {ref} 坐标 {positions[ref]} 超出分区 {zone.name} 边界")
        return self


class ModuleDrawing(Drawing):
    """允许公开端口只有一个实体引脚的局部计划，整页展开后恢复完整网表约束。

    Attributes:
        nets: 局部计划中的网络与实体引脚，单脚网络必须由模块声明为端口。
    """

    nets: dict[Name, Annotated[list[Name], Field(min_length=1)]] = Field(min_length=1)


class SchematicData(TypedDict):
    """双 EDA 统一回读的原理图事实。

    Attributes:
        components: 按位号索引的器件属性。
        nets: 网名到物理引脚列表的映射。
        functions: 以位号和物理脚号为键的引脚功能。
        sha256: KiCad 顶层原理图或嘉立创 ENET 文件指纹。
        verification: 嘉立创制造网表与独立清单的对照结果。
        instances: 嘉立创原生器件实例与制造网表的不一致项。
    """

    components: dict[str, dict]
    nets: dict[str, list[str]]
    functions: dict[str, str]
    sha256: NotRequired[str]
    verification: NotRequired[dict]
    instances: NotRequired[list[str]]
