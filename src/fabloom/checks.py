"""共享工程规则、契约校验、原生检查和图面导出。"""

import math
import re
from itertools import combinations
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field, ValidationError, model_validator

from .adapters.kicad.author import Name, StrictModel
from .adapters.kicad.read import native_check, render
from .project import get_project_context, inspect_design, sources


class Pin(StrictModel):
    """固件和原理图约定的一个引脚。

    Attributes:
        pin: 位号和引脚号，以点分隔。
        net: KiCad 导出的完整网名。
        voltage_v: 约定的电平上限，单位为伏。
        role: 网络用途，晶振填写 crystal_clock，整网电源主干填写 power_trunk。
        gpio: 控制器的 GPIO 编号，非控制器端点留空。
        bypass_pin: 同网去耦电容电源端的位号和焊盘号，省略时不检查距离。
        max_distance_mm: 去耦焊盘中心到电源脚中心的上限，默认 3 毫米。
    """

    pin: str = Field(pattern=r"^[^.\s]+\.[^.\s]+$")
    net: Name
    voltage_v: float = Field(ge=0)
    role: Name = "signal"
    gpio: int | None = Field(default=None, ge=0)
    bypass_pin: str | None = Field(default=None, pattern=r"^[^.\s]+\.[^.\s]+$")
    max_distance_mm: float = Field(default=3.0, gt=0)


class PinMap(StrictModel):
    """引脚契约。

    Attributes:
        pins: 需要跨端约束的引脚列表。
    """

    pins: list[Pin]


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


RULES: list[dict[str, str | int]] = [
    {
        "rule_id": "PCB_BYPASS_DISTANCE",
        "stage": "pcb",
        "scope": "power",
        "component": "capacitor",
        "severity": "error",
        "description": "指定的去耦电容电源端须与电源脚同网且距离满足契约。",
        "basis": "引脚契约与原生焊盘中心，默认上限 3 mm，重复焊盘取最近的一对",
        "capability": "automatic",
        "remediation": "核对供电脚和电容极性，将电容移近电源脚并复核实际回流环路。",
    },
    {
        "rule_id": "PCB_TRACK_ANGLE",
        "stage": "pcb",
        "scope": "all",
        "component": "all",
        "severity": "error",
        "description": "直线段须沿水平、垂直或 45 度方向，独立两段连接避免直角和锐角。",
        "basis": "工作区布线规范，按原生铜层、网络和端点统计，分支和圆弧单独复核",
        "capability": "automatic",
        "remediation": "在报告坐标附近采用 45 度切角或圆弧，复核分支和回流。",
    },
    {
        "rule_id": "PCB_TRACK_WIDTH",
        "stage": "pcb",
        "scope": "all",
        "component": "all",
        "severity": "error",
        "description": "普通信号 6 至 8 mil，明确声明的整网电源主干 20 至 40 mil。",
        "basis": "工作区线宽规范和引脚契约的网络用途，混合电源网络需按实际负载复核",
        "capability": "automatic",
        "remediation": "按网络用途调整线宽，重新铺铜并运行原生 DRC。",
    },
    {
        "rule_id": "STENCIL_APERTURES",
        "stage": "manufacturing",
        "scope": "top_paste",
        "component": "all",
        "severity": "error",
        "description": "核对顶层钢网的矩形开窗和裸铜测试点禁焊膏区。",
        "basis": "机械契约中的定位点和装配要求，原生导出的板框与钢网层",
        "capability": "automatic",
        "remediation": "检查封装焊膏扩展、额外钢网图元与器件方向，重新导出后复验。",
    },
    {
        "rule_id": "MECH_ANCHOR",
        "stage": "contracts",
        "scope": "all",
        "component": "connector",
        "severity": "error",
        "description": "机械开口依据的器件位置应与板框相对坐标一致。",
        "basis": "机械契约、板框和原生封装原点",
        "capability": "automatic",
        "remediation": "确认移动范围，修正封装位置或更新开口契约后重新生成外壳。",
    },
    {
        "rule_id": "BOM_IDENTITY",
        "stage": "sourcing",
        "scope": "all",
        "component": "all",
        "severity": "error",
        "description": "逐位号核对厂商、订货型号、采购编码、库存和批量费用。",
        "basis": "原生 XML 网表和采购快照",
        "capability": "automatic",
        "remediation": "在 cost 报告中查找缺项和短缺量，核验替代料后更新清单。",
    },
    {
        "rule_id": "PIN_UNIQUE",
        "stage": "contracts",
        "scope": "all",
        "component": "all",
        "severity": "error",
        "description": "同一实体引脚只能分配一次，同网电平约束应一致。",
        "basis": "引脚契约",
        "capability": "automatic",
        "remediation": "核对复用功能与电平，修正引脚表。",
    },
    {
        "rule_id": "MECH_HOLE",
        "stage": "contracts",
        "scope": "all",
        "component": "hole",
        "severity": "error",
        "description": "安装孔应在板内且互不重叠。",
        "basis": "矩形板机械契约",
        "capability": "automatic",
        "remediation": "调整孔心、直径或板框。",
    },
    {
        "rule_id": "MECH_BOARD",
        "stage": "contracts",
        "scope": "all",
        "component": "all",
        "severity": "error",
        "description": "矩形或圆角矩形板的外形尺寸和声明的圆孔应与原生 PCB 一致。",
        "basis": "机械契约、KiCad 的 Edge.Cuts 中心线和封装钻孔",
        "capability": "automatic",
        "remediation": "核对契约的毫米尺寸、板框中心线和相对左上角的安装孔坐标。",
    },
    {
        "rule_id": "SCH_ERC",
        "stage": "schematic",
        "scope": "all",
        "component": "all",
        "severity": "error",
        "description": "保存后用原生 ERC 检查电气连接。",
        "basis": "KiCad 工程规则",
        "capability": "native",
        "remediation": "按 ERC 报告的引脚和坐标定位问题。",
    },
    {
        "rule_id": "PCB_PARITY",
        "stage": "pcb",
        "scope": "all",
        "component": "all",
        "severity": "error",
        "description": "焊盘网络与原理图匹配，原生 DRC 检查净距、重叠和未连接项。",
        "basis": "KiCad 原生网表和工程 DRC",
        "capability": "native",
        "remediation": "同步封装并修正走线。",
    },
    {
        "rule_id": "PCB_CRYSTAL_NO_VIA",
        "stage": "pcb",
        "scope": "crystal_clock",
        "component": "crystal",
        "severity": "error",
        "description": "外部晶振时钟网络禁止通过过孔换层。",
        "max_via_count": 0,
        "basis": "设计方案第七节，依据 pinmap 的 role 判定范围",
        "capability": "automatic",
        "remediation": "调整晶振和负载电容位置，采用同层短路径连接。",
    },
    {
        "rule_id": "VISUAL",
        "stage": "all",
        "scope": "all",
        "component": "all",
        "severity": "error",
        "description": "逐页核对文字、导线、焊盘、丝印与图形。",
        "basis": "工程视觉审查规范",
        "capability": "manual_review",
        "remediation": "修正冲突并重新导图。",
    },
]


def get_design_rules(
    stage: str | None = None, component: str | None = None, scope: str | None = None
) -> dict[str, object]:
    """按阶段、器件类别与网络用途筛选规则，保留通用项。

    Args:
        stage: contracts、schematic 或 pcb。
        component: 器件类别，如 crystal 或 hole。
        scope: 网络用途，如 crystal_clock。

    Returns:
        适用规则的依据、检查方式、严重程度和修正建议。
    """
    filters = {"stage": stage, "component": component, "scope": scope}
    return {
        "rules": [
            r
            for r in RULES
            if all(value is None or r[key] in (value, "all") for key, value in filters.items())
        ]
    }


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


def validate_contracts(project: Path) -> dict[str, object]:
    """校验启用模块的契约，检查引脚、电平、安装孔与实际网表。

    Args:
        project: 产品工程目录。

    Returns:
        检查状态、缺失资料、违例和需要人工复核的协议项。
    """
    context = get_project_context(project)
    contracts = context["contracts"]
    modules = context["product"]["modules"]
    issues: list[str] = []
    missing: list[str] = []
    manual: list[str] = []
    for module, filename in (
        ("firmware", "pinmap.json"),
        ("enclosure", "mechanical.json"),
        ("software", "protocol.md"),
    ):
        if module in modules and filename not in contracts:
            missing.append(filename)
    if not contracts and not missing:
        missing.append("尚未定义跨端契约")
    design = (
        inspect_design(project) if {"pinmap.json", "mechanical.json"} & contracts.keys() else {}
    )
    try:
        if "pinmap.json" in contracts:
            pins = PinMap.model_validate(contracts["pinmap.json"]).pins
            if not pins:
                missing.append("pinmap.json 的 pins 为空")
            sheet = design["schematic"]
            if not sheet:
                missing.append("原理图")
            seen: set[str] = set()
            gpios: set[tuple[str, int]] = set()
            levels: dict[str, float] = {}
            for pin in pins:
                if pin.gpio is not None:
                    controller = pin.pin.partition(".")[0]
                    if (controller, pin.gpio) in gpios:
                        issues.append(f"{controller} 重复使用 GPIO{pin.gpio}")
                    gpios.add((controller, pin.gpio))
                    # KiCad XML 的 pinfunction 来自符号，防止把 GPIO 编号误作焊盘号。
                    function = (
                        (sheet or {})
                        .get("functions", {})
                        .get(pin.pin, "")
                        .split("/")[0]
                        .split("_")[0]
                    )
                    number = re.fullmatch(r"(?:IO|P[A-Z])(\d+)", function)
                    if number and int(number[1]) != pin.gpio:
                        issues.append(f"{pin.pin} 原生引脚为 {function}，契约为 GPIO{pin.gpio}")
                if pin.pin in seen:
                    issues.append(f"重复分配引脚 {pin.pin}")
                seen.add(pin.pin)
                if levels.setdefault(pin.net, pin.voltage_v) != pin.voltage_v:
                    issues.append(f"同网电平冲突 {pin.net}")
                if sheet and pin.pin not in sheet["nets"].get(pin.net, []):
                    issues.append(f"原理图中的 {pin.pin} 与契约 {pin.net} 不符")
        if "mechanical.json" in contracts:
            size = Mechanical.model_validate(contracts["mechanical.json"])
            if size.inner_planes and design["board"]:
                issues.extend(plane_issues(design["board"], size.inner_planes))
            for ref in size.stencil.keys() - size.anchors.keys():
                issues.append(f"{ref} 钢网区域缺少机械定位点")
            if size.width_mm is None or size.height_mm is None:
                missing.append("机械契约板宽或板高")
            else:
                actual = (design["board"] or {}).get("mechanical")
                if not actual:
                    missing.append("PCB 或 Edge.Cuts 板框")
                elif "manual_review" in actual:
                    manual.append(actual["manual_review"])
                else:
                    for ref, anchor in size.anchors.items():
                        location = design["board"]["footprints"].get(ref, {}).get("board_mm")
                        if not location or math.dist(location, (anchor.x_mm, anchor.y_mm)) > 1e-5:
                            issues.append(
                                f"{ref} 板上坐标 {location} 与机械契约 ({anchor.x_mm}, {anchor.y_mm}) mm 不符"
                            )
                issues.extend(mechanical_issues(size, actual))
        if "protocol.md" in contracts:
            if not any(
                line.strip() and not line.startswith("#")
                for line in contracts["protocol.md"].splitlines()
            ):
                missing.append("通信协议正文")
            else:
                manual.append("逐字段复核通信协议与两端实现。")
    except ValidationError as exc:
        issues.extend(f"字段 {err['loc']} 格式无效 ({err['type']})" for err in exc.errors())
    status = "fail" if issues else "missing" if missing else "manual_review" if manual else "pass"
    return {"status": status, "issues": issues, "missing": missing, "manual_review": manual}


def check_connectivity(project: Path) -> dict[str, object]:
    """逐引脚比较原理图 XML 网表和实际 PCB 焊盘。

    Args:
        project: 产品根目录。

    Returns:
        引脚数量、缺失焊盘、额外焊盘及网络不一致的明细。
    """
    data = inspect_design(project)
    sheet, board = data["schematic"], data["board"]
    if not sheet or not board or not sheet["nets"]:
        return {"status": "missing", "reason": "需要原理图网表和 PCB 文件。"}
    pins = {pin: net for net, members in sheet["nets"].items() for pin in members}
    pads = board["pads"]
    differences = [
        {"pin": key, "schematic": pins.get(key), "board": pads.get(key)}
        for key in sorted(pins.keys() | pads.keys())
        if pins.get(key) != pads.get(key)
    ]
    return {
        "status": "fail" if differences else "pass",
        "pins": len(pins),
        "pads": len(pads),
        "differences": differences,
    }


def check_tracks(board: dict, pins: list[Pin]) -> dict:
    """依据原生线段和契约网络检查方向、转角与线宽。

    Args:
        board: 保存后回读的板数据，坐标和宽度均为毫米。
        pins: 带网络角色的引脚契约。

    Returns:
        含规则编号、网络、层、绝对坐标和修正依据的逐项诊断。
    """
    rules = {r["rule_id"]: r["remediation"] for r in RULES}
    roles: dict[str, set[str]] = {}
    for pin in pins:
        roles.setdefault(pin.net, set()).add(pin.role)
    issues = []
    unchecked = set()
    joints: dict[tuple, list[tuple[float, float]]] = {}
    for track in board["tracks"]:
        net, layer = track["net"], track["layer"][0]
        start, end = track["start"], track["end"]
        info = {"net": net, "layer": layer, "start_mm": start, "end_mm": end}
        uses = roles.get(net, set())
        limits = None
        if uses & {"power_trunk", "usb_supply"}:
            limits = (20, 40)
        elif uses and not uses & {"ground", "power"}:
            limits = (6, 8)
        else:
            unchecked.add(net)
        width = track["width"][0]
        if limits and not limits[0] * 0.0254 - 1e-6 <= width <= limits[1] * 0.0254 + 1e-6:
            issues.append(
                {
                    **info,
                    "rule_id": "PCB_TRACK_WIDTH",
                    "width_mm": width,
                    "limits_mil": list(limits),
                }
            )
        if track["mid"]:
            continue
        dx, dy = end[0] - start[0], end[1] - start[1]
        if min(abs(dx), abs(dy), abs(abs(dx) - abs(dy))) > 2e-6:
            issues.append({**info, "rule_id": "PCB_TRACK_ANGLE"})
        joints.setdefault((net, layer, *start), []).append((dx, dy))
        joints.setdefault((net, layer, *end), []).append((-dx, -dy))
    # 焊盘和过孔处可以独立引出多条支路，分支不按普通转角处理。
    terminals = {(v["net"], *v["at"]) for v in board["vias"]}
    for pin, centers in board["pad_centers_mm"].items():
        terminals.update((board["pads"][pin], *center) for center in centers)
    for (net, layer, x, y), directions in joints.items():
        if len(directions) != 2 or (net, x, y) in terminals:
            continue
        (ax, ay), (bx, by) = directions
        if ax * bx + ay * by >= -1e-9:
            issues.append(
                {"rule_id": "PCB_TRACK_ANGLE", "net": net, "layer": layer, "at_mm": [x, y]}
            )
    for issue in issues:
        issue["remediation"] = rules[issue["rule_id"]]
    return {
        "status": "fail" if issues else "pass",
        "issues": issues,
        "width_review": sorted(unchecked),
        "count": len(board["tracks"]),
    }


def bypass_distances(board: dict, pins: list[Pin]) -> list[dict]:
    """量测契约指定的去耦电容与供电脚的最近中心距。

    Args:
        board: 原生板数据中的焊盘、网络和坐标。
        pins: 带可选去耦要求的引脚契约。

    Returns:
        网络、焊盘号、距离、上限与判定，缺坐标时标记 missing。
    """
    results = []
    positions = board["pad_centers_mm"]
    for pin in pins:
        if not pin.bypass_pin:
            continue
        a, b = pin.pin, pin.bypass_pin
        distance = min(
            (math.dist(x, y) for x in positions.get(a, []) for y in positions.get(b, [])),
            default=None,
        )
        state = "missing"
        if distance is not None:
            same_net = board["pads"][a] == board["pads"][b] == pin.net
            separate = a.partition(".")[0] != b.partition(".")[0]
            state = (
                "pass"
                if same_net and separate and distance <= pin.max_distance_mm + 1e-6
                else "fail"
            )
        results.append(
            {
                "rule_id": "PCB_BYPASS_DISTANCE",
                "pin": a,
                "bypass_pin": b,
                "net": pin.net,
                "distance_mm": distance,
                "limit_mm": pin.max_distance_mm,
                "status": state,
            }
        )
    return results


def check_layout(project: Path) -> dict[str, object]:
    """运行原生 DRC、原理图一致性、布线方向、线宽和晶振过孔规则。

    Args:
        project: 含原理图和板文件的产品根目录。

    Returns:
        原生检查、晶振网络判断、视觉复核状态及综合结果。
    """
    sheet, path = sources(project)
    if not sheet.is_file() or not path.is_file():
        return {"status": "missing", "reason": "原生 DRC 一致性检查需要同名原理图和 PCB。"}
    context = get_project_context(project)
    design = inspect_design(project)
    drc = native_check(path)
    crystal = next(rule for rule in RULES if rule["rule_id"] == "PCB_CRYSTAL_NO_VIA")
    pins = PinMap.model_validate(context["contracts"].get("pinmap.json", {"pins": []})).pins
    clocks = {p.net for p in pins if p.role == crystal["scope"]}
    results = []
    for net in sorted(clocks):
        count = design["board"]["via_count"].get(net, 0)
        state = "pass" if count <= int(crystal["max_via_count"]) else "fail"
        if net not in design["board"]["pads"].values() or net not in design["schematic"]["nets"]:
            state = "missing"
        results.append({"net": net, "via_count": count, "status": state})
    tracks = check_tracks(design["board"], pins)
    bypass = bypass_distances(design["board"], pins)
    statuses = {r["status"] for r in results + bypass} | {drc["status"], tracks["status"]}
    if not pins and (
        "pinmap.json" in context["contracts"] or "firmware" in context["product"]["modules"]
    ):
        statuses.add("missing")
    return {
        "status": "fail"
        if "fail" in statuses
        else "missing"
        if "missing" in statuses
        else "manual_review",
        "drc": drc,
        "tracks": tracks,
        "bypass": bypass,
        "crystal": results,
        "scope": "declared" if pins else "missing",
        "visual": "manual_review",
    }


def render_design(
    project: Path,
    side: Literal["schematic", "front", "back", "inner1", "inner2"] = "schematic",
    region: list[float] | None = None,
) -> dict[str, object]:
    """把指定图面导出为原生 SVG 和供复核的 PNG。

    Args:
        project: 产品根目录。
        side: schematic 为原理图，front 和 back 为顶底面，inner1 和 inner2 为内层。
        region: 图幅相对毫米坐标，依次为左、上、宽、高。

    Returns:
        图片路径与人工复核状态，缺少源文件时返回 missing。
    """
    sheet, pcb = sources(project)
    source = sheet if side == "schematic" else pcb
    if not source.is_file():
        return {"status": "missing", "reason": f"缺少 {source.name}"}
    output = project.resolve() / "audit/renders" / f"{side}-{uuid4().hex[:10]}"
    return {"status": "manual_review", "images": render(source, output, side, region)}
