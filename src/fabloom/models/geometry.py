"""声明可用于板级计算的几何能力，保留旧版回读数据的含义。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class BoardCapabilities:
    """规则可直接使用的几何数据范围。

    Attributes:
        tracks_mm: 线段和过孔已转换为毫米制，铜层名称和圆弧语义已统一。
        filled_copper: 可读取按层、按网区分的实填铜轮廓。
    """

    tracks_mm: bool
    filled_copper: bool


def capabilities(board: dict) -> BoardCapabilities:
    """读取适配器声明并识别尚未记录能力的旧版工程回读。

    Args:
        board: 本轮原生板数据或旧版快照。

    Returns:
        可供规则使用的几何类别。旧版带独立网表核验的板保留原始图元。
    """
    raw = board.get("capabilities")
    if raw is None:
        normalized = "verification" not in board and "tracks" in board
        return BoardCapabilities(normalized, normalized)
    return BoardCapabilities(
        tracks_mm=raw.get("tracks_mm") is True, filled_copper=raw.get("filled_copper") is True
    )
