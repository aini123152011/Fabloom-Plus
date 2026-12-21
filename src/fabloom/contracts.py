"""跨端引脚、机械、钢网与约束契约模型及板框/内层几何校验。"""

import math
from itertools import combinations
from pathlib import Path

from pydantic import Field, model_validator

from .core import Name, StrictModel, digest
from .datasheets import Citation, Document, pdf_path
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
    """装配图中一个矩形焊膏开窗，单位为毫米。

    Attributes:
        dx_mm: 中心相对器件原点向右的偏移。
        dy_mm: 中心相对器件原点向下的偏移。
        width_mm: 旋转到板面后的宽度。
        height_mm: 旋转到板面后的高度。
    """

    dx_mm: float
    dy_mm: float
    width_mm: float = Field(gt=0)
    height_mm: float = Field(gt=0)


class StencilArea(StrictModel):
    """以器件原点为中心的顶层钢网检查区域。

    Attributes:
        width_mm: 检查范围宽度，单位为毫米。
        height_mm: 检查范围高度，单位为毫米。
        openings: 允许的矩形开窗列表，空表表示禁焊膏。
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
        inner_planes: 四层板内一层、内二层预期的独立整面网络，缺省时沿用原生层叠。
    """

    width_mm: float | None = Field(gt=0)
    height_mm: float | None = Field(gt=0)
    holes: list[Hole] = []
    anchors: dict[Name, Anchor] = {}
    stencil: dict[Name, StencilArea] = {}
    inner_planes: tuple[Name, Name] | None = None


def registered_constraints(project: Path) -> Constraints:
    """读取手册和工况，供选型、制造和验收使用。

    Args:
        project: 产品根目录。

    Returns:
        已校验的约束，未启用时返回空配置。
    """
    path = project / "contracts/constraints.json"
    if not path.is_file():
        return Constraints()
    return Constraints.model_validate_json(path.read_text(encoding="utf-8-sig"))


def registered_documents(project: Path) -> dict[str, Document]:
    """获取已登记的手册。

    Args:
        project: 产品目录。

    Returns:
        位号到厂商文档的映射。
    """
    return registered_constraints(project).documents


def datasheet_inputs(project: Path) -> dict[str, str]:
    """计算已登记手册的实际指纹，保留旧工程验收摘要。

    Args:
        project: 产品目录。

    Returns:
        以工程相对路径为键的手册摘要，缺件由约束检查报告。
    """
    inputs = {}
    for document in registered_documents(project).values():
        file = pdf_path(project, document.file)
        key = f"datasheets/{file.name}"
        if key not in inputs and file.is_file():
            inputs[key] = digest(file)
    return inputs


def plane_issues(board: dict, planes: tuple[str, str]) -> list[str]:
    """检查内层层序、独立整面网和原生填充结果。

    Args:
        board: 已保存板文件的回读数据。
        planes: 依次为内一层、内二层的网络名称。

    Returns:
        层叠错误、错误网络、未填充或切割参考面的诊断。
    """
    if board["copper_layers"] != ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]:
        return ["机械契约要求四层，实际层叠不符。"]
    issues = []
    if planes[0] == planes[1]:
        issues.append("参考地和供电层需使用独立网络。")
    for layer, net in zip(("In1.Cu", "In2.Cu"), planes, strict=True):
        zones = [z for z in board["zones"] if layer in z["layers"]]
        if len(zones) != 1 or zones[0]["net"] != net or not zones[0]["filled"]:
            issues.append(f"{layer} 需有唯一且已填充的 {net} 铜区。")
        if any(layer in t["layer"] for t in board["tracks"]):
            issues.append(f"{layer} 存在独立走线，请复核整面回流。")
    return issues


def mechanical_issues(size: Mechanical, actual: dict | None) -> list[str]:
    """核对机械契约的内部几何关系和从 PCB 提取的尺寸。

    Args:
        size: 待校验的矩形板尺寸和圆孔列表。
        actual: 板框尺寸和圆形钻孔，缺少板框或需要人工复核时仅校验契约。

    Returns:
        契约冲突或原生文件与契约之间的差异，单位为毫米。
    """
    if size.width_mm is None or size.height_mm is None:
        return []
    issues = []
    for number, hole in enumerate(size.holes, 1):
        clearance = min(hole.x_mm, hole.y_mm, size.width_mm - hole.x_mm, size.height_mm - hole.y_mm)
        if clearance < hole.diameter_mm / 2:
            issues.append(f"安装孔 {number} 超出板框")
    for a, b in combinations(size.holes, 2):
        if math.hypot(a.x_mm - b.x_mm, a.y_mm - b.y_mm) < (a.diameter_mm + b.diameter_mm) / 2:
            issues.append(f"安装孔重叠，孔心为 ({a.x_mm}, {a.y_mm}) 和 ({b.x_mm}, {b.y_mm}) mm")
    if issues or not actual or "manual_review" in actual:
        return issues

    # 比对设计坐标，允许 KiCad 纳米级取整误差。制造公差由工艺要求另行约定。
    if not (
        math.isclose(size.width_mm, actual["width_mm"], abs_tol=1e-6)
        and math.isclose(size.height_mm, actual["height_mm"], abs_tol=1e-6)
    ):
        issues.append(
            f"PCB 板框为 {actual['width_mm']} × {actual['height_mm']} mm，"
            f"契约要求 {size.width_mm} × {size.height_mm} mm"
        )
    # 连接器定位孔等额外钻孔可以存在，每个声明的安装孔必须独立匹配一次。
    available = list(actual["round_drills"])
    for number, hole in enumerate(size.holes, 1):
        for drill in available:
            if all(math.isclose(drill[k], v, abs_tol=1e-6) for k, v in hole.model_dump().items()):
                available.remove(drill)
                break
        else:
            issues.append(
                f"PCB 缺少匹配的安装孔 {number}，孔心 ({hole.x_mm}, {hole.y_mm}) mm，"
                f"孔径 {hole.diameter_mm} mm"
            )
    return issues
