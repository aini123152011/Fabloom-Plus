"""筛选可量测的走线并计算其总长度。"""

import math
from collections import Counter

from ..models.evidence import Report
from ..models.geometry import capabilities


def segments(board: dict, net: str, report: Report) -> list[dict]:
    """获取可按直线精确量测的线段，避免将圆弧弦长误作布线长度。

    Args:
        board: 原生板数据。
        net: 待检查网络。
        report: 接收缺件与特殊拓扑提示。

    Returns:
        直线段列表，资料缺失或含圆弧时留空。
    """
    if not capabilities(board).tracks_mm:
        issues = board.get("geometry_issues", {})
        reason = issues.get("layers") or issues.get("tracks_mm", "请复核原生走线。")
        report.missing.append(f"{net} 缺少已转换为毫米的走线几何。{reason}")
        return []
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
