"""根据产品声明选择 EDA 后端，统一原生回读、检查、版面与图面操作。"""

from pathlib import Path
from typing import Literal

from .easyeda.backend import EasyEdaBackend
from .kicad.backend import KiCadBackend

EdaKind = Literal["kicad", "easyeda"]
Backend = KiCadBackend | EasyEdaBackend


def backend_for(root: Path, name: str, eda: EdaKind) -> Backend:
    """将工程位置和名称绑定到对应编辑器。

    Args:
        root: 产品根目录。
        name: 产品原生文件的共同名称。
        eda: 产品声明的编辑器。

    Returns:
        提供工程回读、原生核验、版面与图面操作的后端。
    """
    if eda == "easyeda":
        return EasyEdaBackend(root.resolve(), name)
    return KiCadBackend(root.resolve(), name)
