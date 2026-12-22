"""两种原生编辑器共用的检查类型和图面名称。"""

from typing import Literal

CheckKind = Literal["erc", "drc"]
RenderSide = Literal["schematic", "front", "back", "inner1", "inner2"]
VisualSide = Literal[RenderSide, "gerber-top", "gerber-bottom"]
