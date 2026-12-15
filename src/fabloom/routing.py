"""使用保存后的铜层几何和工况约束筛查布线、电源完整性和 EMC 风险。"""

import math
from collections import Counter
from typing import Literal

from pydantic import Field, NonNegativeFloat, PositiveFloat
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from .adapters.kicad.author import Name, StrictModel
from .electrical import Endpoint, Report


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


def segments(board: dict, net: str, report: Report) -> list[dict]:
    """获取可按直线精确量测的线段，避免将圆弧弦长误作布线长度。

    Args:
        board: 原生板数据。
        net: 待检查网络。
        report: 接收缺件与特殊拓扑提示。

    Returns:
        直线段列表，资料缺失或含圆弧时留空。
    """
    tracks = [track for track in board["tracks"] if track["net"] == net]
    if not tracks:
        report.missing.append(f"{net} 缺少实布走线。")
    if any(track["mid"] for track in tracks):
        report.manual_review.append(f"{net} 含圆弧，请复核完整路径。")
        return []
    return tracks


def trace_length(tracks: list[dict], board: dict, net: str, report: Report) -> float:
    """求线段总长度，并标明总长度与实际源到负载路径可能不同的网络。

    Args:
        tracks: 同一网络的直线段。
        board: 原生板数据。
        net: 网络名。
        report: 接收复杂拓扑提示。

    Returns:
        各层直线段长度之和，单位为毫米。
    """
    ends = Counter(tuple(t[side]) for t in tracks for side in ("start", "end"))
    if (
        board["via_count"].get(net)
        or max(ends.values()) > 2
        or list(ends.values()).count(1) != 2
        or list(board["pads"].values()).count(net) > 2
    ):
        report.manual_review.append(f"{net} 存在多端、分支或换层，须按实际电流路径复核总长和过孔。")
    return sum(math.dist(t["start"], t["end"]) for t in tracks)


def check_power(rule: PowerTrace, board: dict, report: Report) -> None:
    """以 IPC-2221 经验式和铜电阻温度系数估算最小线宽。

    Args:
        rule: 载流工况和压降预算。
        board: 实布板数据。
        report: 接收线宽建议、压降估算和超限项。
    """
    tracks = segments(board, rule.net, report)
    if not tracks:
        return
    length = trace_length(tracks, board, rule.net, report)
    design_length = max(length, rule.length_mm or 0)
    thickness = rule.copper_um / 1000
    # 铜在 20 ℃ 时电阻率单位为 Ω·mm，内层按较低的载流系数筛查。
    rho = 1.724e-5 * (1 + 0.00393 * (rule.ambient_c + rule.rise_c - 20))
    coefficient = 0.024 if any(t["layer"][0] not in ("F.Cu", "B.Cu") for t in tracks) else 0.048
    area_mil2 = (rule.current_a / (coefficient * rule.rise_c**0.44)) ** (1 / 0.725)
    thermal = area_mil2 * 0.0254**2 / thickness
    resistive = 1000 * rho * design_length * rule.current_a / (rule.drop_mv * thickness)
    width = min(t["width"][0] for t in tracks)
    drop = (
        1000
        * rho
        * rule.current_a
        / thickness
        * sum(math.dist(t["start"], t["end"]) / t["width"][0] for t in tracks)
    )
    required = max(thermal, resistive)
    report.record(
        "power",
        rule.net,
        [rule.evidence],
        length_mm=length,
        width_mm=width,
        thermal_mm=thermal,
        resistive_mm=resistive,
        required_mm=required,
        drop_mv=drop,
    )
    if width < required or drop > rule.drop_mv:
        report.issues.append(
            f"{rule.net} 最窄 {width:.4g} mm，工况要求至少 {required:.4g} mm，估算压降 {drop:.4g} mV。"
        )
    report.manual_review.append(f"{rule.net} 请按实板散热、并联铜区和回流路径核对 IPC-2221 初估。")


def check_signal(rule: Signal, board: dict, report: Report) -> None:
    """以零厚度单端微带近似计算各段阻抗及传播时延。

    Args:
        rule: 叠层与信号约束。
        board: 实布板数据。
        report: 接收估算结果、配对长度差和适用范围。
    """
    tracks = segments(board, rule.net, report)
    if not tracks:
        return
    if any(t["layer"][0] not in ("F.Cu", "B.Cu") for t in tracks):
        report.manual_review.append(f"{rule.net} 含内层走线，请用对应叠层模型求解。")
        return
    length = trace_length(tracks, board, rule.net, report)
    delay = 0.0
    impedances = []
    for track in tracks:
        ratio = track["width"][0] / rule.height_mm
        effective = (rule.er + 1) / 2 + (rule.er - 1) / 2 / math.sqrt(1 + 12 / ratio)
        if ratio <= 1:
            impedance = 60 / math.sqrt(effective) * math.log(8 / ratio + ratio / 4)
        else:
            impedance = (
                120
                * math.pi
                / (math.sqrt(effective) * (ratio + 1.393 + 0.667 * math.log(ratio + 1.444)))
            )
        impedances.append(impedance)
        delay += math.dist(track["start"], track["end"]) * math.sqrt(effective) / 0.299792458
    if delay > rule.delay_ps or any(
        not rule.impedance_ohm[0] <= z <= rule.impedance_ohm[1] for z in impedances
    ):
        report.issues.append(f"{rule.net} 估算时延或阻抗超出设计预算。")
    skew = None
    if rule.match_net or rule.skew_mm is not None:
        if not rule.match_net or rule.skew_mm is None or rule.match_net == rule.net:
            report.missing.append(f"{rule.net} 需要另一配对网络与长度差判据。")
        elif other := segments(board, rule.match_net, report):
            skew = abs(length - trace_length(other, board, rule.match_net, report))
            if skew > rule.skew_mm:
                report.issues.append(f"{rule.net} 和 {rule.match_net} 长度差 {skew:g} mm 超限。")
    report.record(
        "signal",
        rule.net,
        [rule.evidence],
        length_mm=length,
        skew_mm=skew,
        delay_ps=delay,
        impedance_ohm=[min(impedances), max(impedances)],
    )
    report.manual_review.append(f"{rule.net} 零铜厚单端微带估算，需复核阻焊、耦合和实际叠层。")


def check_return(rule: ReturnPath, board: dict, report: Report) -> None:
    """将走线中心线投影到指定参考层的实填铜，查找跨分割区段。

    Args:
        rule: 参考层和参考网络。
        board: 包含已保存填充多边形的板数据。
        report: 接收缺失项与缺口坐标。
    """
    tracks = [t for t in segments(board, rule.net, report) if t["layer"] == [rule.layer]]
    fills = [
        Polygon(f["points"]).buffer(0)
        for f in board.get("filled_copper", [])
        if f["layer"] == rule.plane and f["net"] == rule.reference and len(f["points"]) >= 3
    ]
    if not fills or not tracks or rule.plane == rule.layer:
        report.missing.append(
            f"{rule.net} 缺少 {rule.layer} 走线或独立的 {rule.plane} 实填 {rule.reference} 参考面。"
        )
        return
    # KiCad 填充轮廓可能用往返重合线连接孔洞，先规范化再做逐段差集。
    copper = unary_union(fills)
    gaps = []
    for track in tracks:
        gap = LineString([track["start"], track["end"]]).difference(copper)
        if gap.length > 1e-6:
            gaps.append({"bounds_mm": gap.bounds, "length_mm": gap.length})
    report.record("return", rule.net, [rule.evidence], plane=rule.plane, gaps=gaps)
    if gaps:
        report.issues.append(f"{rule.net} 在 {rule.plane} 参考铜面有 {len(gaps)} 段投影缺口。")
    report.manual_review.append(f"{rule.net} 须复核参考面连通性、换层回流、焊盘和缝合过孔。")


def check_routing(spec: Routing, board: dict, report: Report) -> None:
    """核对已声明的板级约束，近似模型保留人工复核项。

    Args:
        spec: 板级工况和约束。
        board: 已保存的原生板数据。
        report: 本次核验结果。
    """
    for power in spec.power:
        check_power(power, board, report)
    for signal in spec.signals:
        check_signal(signal, board, report)
    for path in spec.returns:
        check_return(path, board, report)
    for pair in spec.separation:
        left = segments(board, pair.victim, report)
        right = segments(board, pair.aggressor, report)
        distances = [
            LineString([a["start"], a["end"]]).distance(LineString([b["start"], b["end"]]))
            - (a["width"][0] + b["width"][0]) / 2
            for a in left
            for b in right
            if a["layer"] == b["layer"]
        ]
        if not distances:
            report.manual_review.append(f"{pair.victim} 与 {pair.aggressor} 需复核跨层耦合。")
            continue
        report.record(
            "separation",
            pair.victim,
            [pair.evidence],
            aggressor=pair.aggressor,
            gap_mm=min(distances),
        )
        if min(distances) < pair.clearance_mm:
            report.issues.append(f"{pair.victim} 与 {pair.aggressor} 同层间距不足。")
        report.manual_review.append(f"{pair.victim} 请结合平行长度和上升沿复核串扰。")
    for place in spec.placement:
        first, second = place.pins
        centers = board["pad_centers_mm"]
        if not centers.get(first) or not centers.get(second):
            report.missing.append(f"{first} 或 {second} 缺少焊盘位置。")
            continue
        distance = min(math.dist(a, b) for a in centers[first] for b in centers[second])
        net = board["pads"].get(first)
        if place.kind == "isolation":
            invalid = distance < place.distance_mm
        else:
            invalid = (
                not net
                or net != board["pads"].get(second)
                or distance > place.distance_mm
                or first == second
            )
        if invalid or (place.kind == "crystal" and board["via_count"].get(net)):
            report.issues.append(
                f"{first} 与 {second} 的 {place.kind} 网络、距离或过孔不符合要求。"
            )
        report.record(place.kind, first, [place.evidence], other=second, distance_mm=distance)
        report.manual_review.append(f"{first} 与 {second} 请看图复核器件边界、下方铜皮和实际路径。")
    for pdn in spec.pdn:
        if pdn.net not in board["pads"].values():
            report.missing.append(f"{pdn.net} 缺少电源焊盘。")
            continue
        target = pdn.ripple_mv / pdn.step_a
        droop = pdn.step_a * (pdn.esr_mohm + 1000 * pdn.duration_us / pdn.capacitance_uf)
        report.record("pdn", pdn.net, [pdn.evidence], target_mohm=target, droop_mv=droop)
        if droop > pdn.ripple_mv:
            report.issues.append(f"{pdn.net} 阶跃下陷估算 {droop:g} mV 超预算。")
        report.manual_review.append(f"{pdn.net} 请复核寄生电感、频域阻抗和稳压环路实测。")
