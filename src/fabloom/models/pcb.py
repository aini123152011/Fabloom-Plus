"""PCB 布局计划、走线约束和双 EDA 原生回读。"""

from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import Field, model_validator
from shapely.geometry import Polygon

from ..core import Name, Point, StrictModel


class Placement(StrictModel):
    """顶面器件定位约束，单位为毫米。

    Attributes:
        at: 相对板框左上角或父器件原点的坐标，右下为正。
        relative_to: 依赖的位号，默认相对板框。
        angle: 逆时针角度，省略时保留原始方向。
        label: 相对器件原点的位号偏移，仅用于显式调整位号。
        alternatives: 初次布局时允许尝试的备选偏移，单位与 at 相同。
    """

    at: Point
    relative_to: Name | None = None
    angle: float | None = None
    label: Point | None = None
    alternatives: list[Point] = []


class Trace(StrictModel):
    """通过引脚或控制点限定的单层连接。

    Attributes:
        net: 原生网名。
        nodes: 顺序经过的位号.焊盘号或相对板框的毫米坐标。
        width_mm: 线宽，默认 0.20 毫米。
        side: 走线面，默认顶面。
        clearance_mm: 可选异网铜净距，单位为毫米。指定后逐段搜索避障路径。
    """

    net: Name
    nodes: list[Name | Point] = Field(min_length=2)
    width_mm: float = Field(default=0.2, gt=0)
    side: Literal["front", "back"] = "front"
    clearance_mm: float | None = Field(default=None, gt=0)


class Mark(StrictModel):
    """新增的顶层丝印。

    Attributes:
        text: 标注内容。
        at: 相对板框左上角的中心坐标，单位为毫米。
    """

    text: Name
    at: Point


class BoardPlan(StrictModel):
    """从空板创建或对原生 PCB 局部改版的计划。

    Attributes:
        create: 是否在已同步的空板上创建板框。
        radius_mm: 新板圆角半径，单位为毫米。
        place: 目标位号、布局及文字位置。
        traces: 新增的连接路径，拐点由实际焊盘位置确定。
        vias: 各网的通孔位置，默认孔径 0.30 毫米。
        plane: 新板底层整面覆铜的网名。
        front_plane: 新板顶层整面覆铜的网名，省略时仅按已有层配置铺铜。
        thermal_relief: 外层覆铜使用热焊盘，间隙 0.25 mm、桥宽 0.32 mm，默认直连。
        inner_planes: 新建四层板时依次给出内层参考地和电源网名。
        power_partitions: 内二层额外电源网及其多边形顶点，单位为毫米，原点在板框左上角。
        marks: 新增丝印。
        expected_sha256: 可选的原板摘要，用于拒绝过期计划。
    """

    create: bool = False
    radius_mm: float = Field(default=1.5, gt=0)
    place: dict[Name, Placement] = {}
    traces: list[Trace] = []
    vias: dict[Name, list[Point]] = {}
    plane: Name | None = None
    front_plane: Name | None = None
    thermal_relief: bool = False
    inner_planes: tuple[Name, Name] | None = None
    power_partitions: dict[Name, Annotated[list[Point], Field(min_length=3)]] = {}
    marks: list[Mark] = []
    expected_sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def check_scope(self) -> "BoardPlan":
        """限制板框和整板覆铜的创建时机。

        Returns:
            具备具体操作的改版计划。

        Raises:
            ValueError: 缺少操作、覆铜时机错误、分区冲突或多边形无效。
        """
        if not any((self.place, self.traces, self.vias, self.marks)):
            raise ValueError("计划中缺少布局或布线操作。")
        if self.thermal_relief and not (self.plane or self.front_plane):
            raise ValueError("热焊盘需要指定外层覆铜网络。")
        if (self.plane or self.front_plane or self.inner_planes) and not self.create:
            raise ValueError("整面覆铜仅用于初次布局。")
        if self.inner_planes and self.inner_planes[0] == self.inner_planes[1]:
            raise ValueError("两个内层需分别指定参考地和电源。")
        if self.power_partitions and not self.inner_planes:
            raise ValueError("电源分区需要声明四层板的参考地和主电源。")
        polygons: list[Polygon] = []
        for net, points in self.power_partitions.items():
            if net in (self.inner_planes or ()):
                raise ValueError(f"供电分区 {net} 与内层整面网络重复。")
            polygon = Polygon(points)
            if not polygon.is_valid or polygon.area == 0:
                raise ValueError(f"供电分区 {net} 的多边形自交或退化。")
            if any(polygon.intersection(other).area > 0 for other in polygons):
                raise ValueError(f"供电分区 {net} 与其他分区重叠。")
            polygons.append(polygon)
        if any(p.alternatives for p in self.place.values()) and (
            not self.create or not self.traces
        ):
            raise ValueError("备选位置仅用于已声明走线的初次布局。")
        return self


class BoardData(TypedDict):
    """按位号、引脚和网络索引的板级回读，保留各编辑器的原始图元。

    Attributes:
        footprints: 按位号索引的封装位置、板面与旋转角。
        pads: 焊盘到网络的映射，悬空焊盘允许空值。
        pad_centers_mm: 同号实体焊盘的中心坐标列表，单位为毫米。
        coordinate_step_mm: 原生端点坐标的存储步距，单位为毫米。
        mechanical: 板框、钻孔或待核提示，缺少板框时可为空。
        capabilities: 是否提供可量测的毫米制走线和实填铜几何。
        geometry_issues: 按几何类别记录无法量测的原因。
        copper_layers: 编辑器中的铜层名称或层号。
        via_count: 每个网络的过孔数量。
        vias: 过孔记录。
        tracks: 走线记录，量测前先核对几何能力。
        zones: 铜区记录。
        filled_copper: 按需读取的实填铜多边形。
        sha256: KiCad 原生文件指纹。
        verification: 嘉立创独立清单与原生焊盘的比对结果。
    """

    footprints: dict[str, dict]
    pads: dict[str, str | None]
    pad_centers_mm: dict[str, list[list[float]]]
    coordinate_step_mm: NotRequired[float]
    mechanical: dict | None
    capabilities: dict[str, bool]
    geometry_issues: NotRequired[dict[str, str]]
    copper_layers: list[str | int]
    via_count: dict[str, int]
    vias: list[dict]
    tracks: list[dict]
    zones: list[dict]
    filled_copper: NotRequired[list[dict]]
    sha256: NotRequired[str]
    verification: NotRequired[dict]
