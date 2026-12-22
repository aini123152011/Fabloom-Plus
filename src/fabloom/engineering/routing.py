"""核算走线载流、信号完整性、器件位置与供电预算。"""

import math

from ..core import MIL_TO_MM
from ..models.evidence import Report
from ..models.routing import PowerTrace, Routing, Signal
from .emc import check_emc
from .geometry import segments, trace_length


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
    thermal = area_mil2 * MIL_TO_MM**2 / thickness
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
    check_emc(spec, board, report)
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
        elif place.kind == "crystal" and "via_nets" in board.get("geometry_issues", {}):
            report.missing.append(f"{net} 存在缺少网络信息的过孔，请核对晶振换层。")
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
