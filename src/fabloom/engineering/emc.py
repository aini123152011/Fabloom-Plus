"""用参考面实填铜和同层走线间距核对回流和串扰风险。"""

from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from ..models.evidence import Report
from ..models.geometry import capabilities
from ..models.routing import ReturnPath, Routing
from .geometry import segments


def check_return(rule: ReturnPath, board: dict, report: Report) -> None:
    """将走线中心线投影到指定参考层的实填铜，查找跨分割区段。

    Args:
        rule: 参考层和参考网络。
        board: 包含已保存填充多边形的板数据。
        report: 接收缺失项与缺口坐标。
    """
    if not capabilities(board).filled_copper:
        issues = board.get("geometry_issues", {})
        reason = issues.get("layers") or issues.get("filled_copper", "请重铺铜并保存。")
        report.missing.append(f"{rule.net} 缺少 {rule.plane} 实填铜几何。{reason}")
        return
    tracks = [t for t in segments(board, rule.net, report) if t["layer"] == [rule.layer]]
    fills = [
        Polygon(f["points"], f.get("holes")).buffer(0)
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


def check_emc(spec: Routing, board: dict, report: Report) -> None:
    """检查回流投影及耦合走线间距。

    Args:
        spec: 声明的回流与间距约束。
        board: 原生 PCB 回读数据。
        report: 记录缺失的几何和超限位置。
    """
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
