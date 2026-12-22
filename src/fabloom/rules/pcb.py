"""对焊盘、走线和过孔执行板级几何规则。"""

import math
from typing import Any

from ..core import MIL_TO_MM
from ..models import Pin
from .registry import RULES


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
    # 两端各有两个取整坐标，比较两轴投影时最多累积两个步距。
    tolerance = 2 * board.get("coordinate_step_mm", 1e-6) + 1e-12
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
        if limits and not limits[0] * MIL_TO_MM - 1e-6 <= width <= limits[1] * MIL_TO_MM + 1e-6:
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
        if min(abs(dx), abs(dy), abs(abs(dx) - abs(dy))) > tolerance:
            issues.append({**info, "rule_id": "PCB_TRACK_ANGLE"})
        joints.setdefault((net, layer, *start), []).append((dx, dy))
        joints.setdefault((net, layer, *end), []).append((-dx, -dy))
    # 焊盘和过孔处可以独立引出多条支路，分支不按普通转角处理。
    vias = {(v["net"], *v["at"]) for v in board["vias"]}
    pad_centers: dict[str, list[list[float]]] = {}
    for pin, centers in board["pad_centers_mm"].items():
        if net := board["pads"].get(pin):
            pad_centers.setdefault(net, []).extend(centers)
    for (net, layer, x, y), directions in joints.items():
        if len(directions) != 2 or (net, x, y) in vias:
            continue
        (ax, ay), (bx, by) = directions
        if ax * bx + ay * by >= -1e-9:
            # 封装库按 0.1 mil 标注尺寸，允许落在同网盘心 0.1 mil 内的独立引出。
            if any(math.dist((x, y), p) <= 0.1 * MIL_TO_MM for p in pad_centers.get(net, [])):
                continue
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
        if distance is not None and a in board["pads"] and b in board["pads"]:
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


def crystal_via_checks(design: dict, pins: list[Pin]) -> list[dict[str, Any]]:
    """按晶振时钟角色核对板上是否存在过孔换层，兼容 KiCad 与嘉立创专业版。

    Args:
        design: 已回读的原理图与板级数据。
        pins: 已解析的引脚契约列表。

    Returns:
        每个晶振网络的过孔计数与通过状态。
    """
    crystal = next(rule for rule in RULES if rule["rule_id"] == "PCB_CRYSTAL_NO_VIA")
    clocks = {p.net for p in pins if p.role == crystal["scope"]}
    results = []
    for net in sorted(clocks):
        count = design["board"]["via_count"].get(net, 0)
        state = "pass" if count <= int(crystal["max_via_count"]) else "fail"
        if (
            net not in design["board"]["pads"].values()
            or net not in design["schematic"]["nets"]
            or (state == "pass" and "via_nets" in design["board"].get("geometry_issues", {}))
        ):
            state = "missing"
        results.append({"net": net, "via_count": count, "status": state})
    return results
