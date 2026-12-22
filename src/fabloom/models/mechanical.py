"""板框、安装孔、锚点和钢网开口契约。"""

from pydantic import Field, model_validator
from shapely.geometry import Polygon

from ..core import Name, StrictModel


class Hole(StrictModel):
    """以板框左上角为原点的圆形安装孔。

    Attributes:
        x_mm: 向右的孔心距离，单位为毫米。
        y_mm: 向下的孔心距离，单位为毫米。
        diameter_mm: 成品孔径，单位为毫米。
    """

    x_mm: float
    y_mm: float
    diameter_mm: float = Field(gt=0)


class Anchor(StrictModel):
    """与外壳配合的器件定位点，原点为板框左上角。

    Attributes:
        x_mm: 向右的距离，单位为毫米。
        y_mm: 向下的距离，单位为毫米。
    """

    x_mm: float = Field(ge=0)
    y_mm: float = Field(ge=0)


class Aperture(StrictModel):
    """板面坐标系中的焊膏开窗，单位为毫米。

    Attributes:
        dx_mm: 中心相对器件原点向右的偏移。
        dy_mm: 中心相对器件原点向下的偏移。
        width_mm: 旋转到板面后的宽度。
        height_mm: 旋转到板面后的高度。
        radius_mm: 矩形圆角半径，默认直角。
        outline_mm: 异形开窗轮廓，坐标相对开窗包围盒中心，向右向下为正。
    """

    dx_mm: float
    dy_mm: float
    width_mm: float = Field(gt=0)
    height_mm: float = Field(gt=0)
    radius_mm: float = Field(ge=0, default=0)
    outline_mm: list[tuple[float, float]] | None = Field(default=None, min_length=3)

    @model_validator(mode="after")
    def check_shape(self) -> "Aperture":
        """核对轮廓与声明的开窗尺寸。

        Returns:
            通过形状检查的开窗。

        Raises:
            ValueError: 圆角越界、轮廓自交或尺寸与包围盒不符。
        """
        if 2 * self.radius_mm > min(self.width_mm, self.height_mm):
            raise ValueError("钢网圆角超过开窗尺寸。")
        if self.outline_mm is not None:
            polygon = Polygon(self.outline_mm)
            if self.radius_mm or not polygon.is_valid:
                raise ValueError("异形开窗需要简单多边形，圆角应包含在轮廓内。")
            x, y = self.width_mm / 2, self.height_mm / 2
            for actual, target in zip(polygon.bounds, (-x, -y, x, y), strict=True):
                if abs(actual - target) > 1e-6:
                    raise ValueError("异形开窗轮廓与声明的包围盒不符。")
        return self


class StencilArea(StrictModel):
    """以器件原点为中心的顶层钢网检查区域。

    Attributes:
        width_mm: 检查范围宽度，单位为毫米。
        height_mm: 检查范围高度，单位为毫米。
        openings: 允许的开窗列表，空表表示禁焊膏。
    """

    width_mm: float = Field(gt=0)
    height_mm: float = Field(gt=0)
    openings: list[Aperture]

    @model_validator(mode="after")
    def inside(self) -> "StencilArea":
        """核对开窗边界。

        Returns:
            已核对的钢网区域。

        Raises:
            ValueError: 开窗超出声明范围。
        """
        for pad in self.openings:
            if (
                2 * abs(pad.dx_mm) + pad.width_mm > self.width_mm + 1e-6
                or 2 * abs(pad.dy_mm) + pad.height_mm > self.height_mm + 1e-6
            ):
                raise ValueError("钢网开窗超出检查区域。")
        return self


class Mechanical(StrictModel):
    """矩形板外形与安装孔契约。

    Attributes:
        width_mm: 板宽，单位为毫米。
        height_mm: 板高，单位为毫米。
        holes: 安装孔位置与直径。
        anchors: 位号对应的板框相对坐标，用于同步外壳开口。
        stencil: 按器件定位的顶层钢网规则，默认不指定局部开窗。
        inner_planes: 四层板内一层的参考地与内二层的主电源，缺省时沿用原生层叠。
        power_partitions: 内二层另设的供电网络，每个网络对应一个已填充铜区。
    """

    width_mm: float | None = Field(gt=0)
    height_mm: float | None = Field(gt=0)
    holes: list[Hole] = []
    anchors: dict[Name, Anchor] = {}
    stencil: dict[Name, StencilArea] = {}
    inner_planes: tuple[Name, Name] | None = None
    power_partitions: list[Name] = []

    @model_validator(mode="after")
    def validate_partitions(self) -> "Mechanical":
        """检查分区是否具有明确且互不冲突的内层分配。

        Returns:
            经核对的机械契约。

        Raises:
            ValueError: 缺少内层声明或分区与其他网络重复。
        """
        if self.power_partitions:
            if not self.inner_planes:
                raise ValueError("电源分区需要声明四层板的参考地和主电源。")
            nets = [*self.inner_planes, *self.power_partitions]
            if len(set(nets)) != len(nets):
                raise ValueError("参考地、主电源和各供电分区需要不同的网络。")
        return self
