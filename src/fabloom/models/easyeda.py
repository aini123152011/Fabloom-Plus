"""专业版图元改版计划，使用原生图元编号和单位。"""

from pydantic import Field, model_validator

from ..core import Name, StrictModel


class Move(StrictModel):
    """移动一处现有图元，要求文字和原位置同时吻合。

    Attributes:
        text: 原文字内容，区分大小写。
        before: 原坐标，原理图使用编辑器坐标，PCB 使用 mil。
        after: 目标坐标，单位同原坐标。
    """

    text: Name
    before: tuple[float, float]
    after: tuple[float, float]


class Via(StrictModel):
    """专业版通孔计划，原点与当前 PCB 文档一致。

    Attributes:
        net: 已通过原生引脚核对的网络名。
        x: 水平坐标，单位 mil，向右为正。
        y: 垂直坐标，单位 mil，向上为正。
        hole_diameter: 钻孔直径，单位 mil。
        diameter: 铜环外径，单位 mil。
    """

    net: Name
    x: float = Field(strict=True)
    y: float = Field(strict=True)
    hole_diameter: float = Field(gt=0, strict=True)
    diameter: float = Field(gt=0, strict=True)

    @model_validator(mode="after")
    def validate_ring(self) -> "Via":
        """检查通孔的有效铜环。

        Returns:
            通过几何检查的过孔。

        Raises:
            ValueError: 钻孔占满或超过焊盘外径。
        """
        if self.hole_diameter >= self.diameter:
            raise ValueError("过孔外径必须大于钻孔直径。")
        return self


class Revision(StrictModel):
    """专业版改版计划，图元按原生编号索引。

    Attributes:
        project: 独立副本的名称前缀。
        schematic: 原理图自由文字位置。
        silk: 板面丝印位置。
        vias: 新增的通孔，按网络、坐标与几何尺寸验收。
        expected_sha256: 可选的基线归档指纹。
    """

    project: str = Field(pattern=r"^[\w -]{1,60}$")
    schematic: dict[Name, Move] = {}
    silk: dict[Name, Move] = {}
    vias: list[Via] = []
    expected_sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_moves(self) -> "Revision":
        """排除空计划和原地移动。

        Returns:
            含有效位移的计划。

        Raises:
            ValueError: 缺少有效操作。
        """
        moves = [*self.schematic.values(), *self.silk.values()]
        if not (moves or self.vias) or any(m.before == m.after for m in moves):
            raise ValueError("请指定新增过孔或有实际位移的原理图文字、PCB 丝印。")
        if len({(v.x, v.y) for v in self.vias}) != len(self.vias):
            raise ValueError("计划中的过孔位置重复。")
        return self
