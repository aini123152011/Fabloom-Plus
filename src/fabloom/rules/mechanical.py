"""核对层叠、参考面和机械定位约束。"""

import math
from collections import Counter
from itertools import combinations

from ..models.evidence import Report
from ..models.geometry import capabilities
from ..models.mechanical import Mechanical


def plane_issues(
    board: dict, planes: tuple[str, str], power_partitions: tuple[str, ...] = ()
) -> list[str]:
    """检查内层层序、完整参考层、指定电源分区及原生填充结果。

    Args:
        board: 已保存板文件的回读数据。
        planes: 依次为内一层、内二层的网络名称。
        power_partitions: 内二层额外电源网，默认只允许主电源。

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
        if layer == "In2.Cu" and power_partitions:
            expected = Counter((net, *power_partitions))
            actual = Counter(z["net"] for z in zones)
            if actual != expected:
                issues.append(f"{layer} 电源铜区应为 {dict(expected)}，实际为 {dict(actual)}。")
            for zone in zones:
                if not zone["filled"]:
                    issues.append(f"{layer} 供电分区 {zone['net']} 未填充。")
        elif len(zones) != 1 or zones[0]["net"] != net or not zones[0]["filled"]:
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


def check_mechanical(size: Mechanical, board: dict | None, report: Report) -> None:
    """核对机械契约的层叠、定位、钢网及板框尺寸。

    Args:
        size: 产品声明的机械约束。
        board: 原生板数据，缺板时仅检查契约并记录缺失项。
        report: 接收违例、缺失资料和待复核项。
    """
    if size.inner_planes and board:
        geometry = capabilities(board)
        if geometry.filled_copper and geometry.tracks_mm:
            report.issues.extend(
                plane_issues(board, size.inner_planes, tuple(size.power_partitions))
            )
        else:
            if board["copper_layers"] and len(board["copper_layers"]) != 4:
                report.issues.append("机械契约要求四层，实际层叠不符。")
            if size.inner_planes[0] == size.inner_planes[1]:
                report.issues.append("参考地和供电层需使用独立网络。")
            report.missing.append("缺少可核对内层网络和填充状态的走线或实填铜几何。")
    for ref in size.stencil.keys() - size.anchors.keys():
        report.issues.append(f"{ref} 钢网区域缺少机械定位点")
    if size.width_mm is None or size.height_mm is None:
        report.missing.append("机械契约板宽或板高")
        return
    actual = board.get("mechanical") if board else None
    report.issues.extend(mechanical_issues(size, actual))
    if not board or not actual:
        report.missing.append("PCB 或 Edge.Cuts 板框")
        return
    if "manual_review" in actual:
        report.manual_review.append(actual["manual_review"])
        return
    for ref, anchor in size.anchors.items():
        location = board["footprints"].get(ref, {}).get("board_mm")
        if not location or math.dist(location, (anchor.x_mm, anchor.y_mm)) > 1e-5:
            report.issues.append(
                f"{ref} 板上坐标 {location} 与机械契约 ({anchor.x_mm}, {anchor.y_mm}) mm 不符"
            )
