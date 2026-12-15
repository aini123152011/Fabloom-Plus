"""展开单页原理图中的可复用模块，保持原生绘图和回读使用同一份计划。"""

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from .adapters.kicad.author import Drawing, Name, Note, Point, StrictModel


class Instance(StrictModel):
    """单个模块在图纸上的实例。

    Attributes:
        block: 本计划内模块名称。
        offset: 相对模块坐标的横纵平移量，单位为毫米。
        refs: 全部位号的显式映射，包含电源符号。
        nets: 全部原生网名的显式映射，局部网名保留前导斜杠。
    """

    block: Name
    offset: Point = (0, 0)
    refs: dict[Name, Name]
    nets: dict[Name, Name]

    def point(self, at: Point) -> Point:
        """把模块坐标平移到图纸位置。

        Args:
            at: 模块中的毫米坐标。

        Returns:
            图纸中的毫米坐标。
        """
        return round(at[0] + self.offset[0], 6), round(at[1] + self.offset[1], 6)

    def pin(self, name: str) -> str:
        """更新位号并保留物理引脚编号。

        Args:
            name: 模块内的位号和引脚。

        Returns:
            实例化后的端点名称。
        """
        ref, _, number = name.partition(".")
        return f"{self.refs[ref]}.{number}"


class Composition(StrictModel):
    """通过实例映射组合多份已校验的单页绘图计划。

    Attributes:
        paper: 目标图纸规格，默认 A4。
        blocks: 名称到普通绘图计划的映射。
        instances: 按绘图顺序排列的模块实例。
    """

    paper: Literal["A5", "A4", "A3"] = "A4"
    blocks: dict[Name, Drawing] = Field(min_length=1)
    instances: list[Instance] = Field(min_length=1)

    def expand(self) -> Drawing:
        """平移所有图元，并通过显式同名网络合并模块端口。

        Returns:
            已重新校验位号、端点和悬空标记的可绘制计划。

        Raises:
            ValueError: 模块缺失、位号映射不完整、标签无依据或电源网被重命名。
        """
        parts, wires = [], []
        notes: list[Note] = []
        floating: list[str] = []
        stacked = {}
        labels: dict[str, list[Point]] = {}
        nets: dict[str, list[str]] = {}
        for item in self.instances:
            block = self.blocks.get(item.block)
            if not block or item.refs.keys() != {p.reference for p in block.parts}:
                raise ValueError(f"{item.block} 模块或位号映射不完整。")
            if item.nets.keys() != block.nets.keys():
                raise ValueError(f"{item.block} 须显式映射全部网络。")
            for name, target in item.nets.items():
                if name != target and (
                    not target.startswith("/")
                    or not name.startswith("/")
                    or name[1:] not in block.labels
                ):
                    raise ValueError(f"仅可重命名带局部标签的网络 {name}。")
                nets.setdefault(target, []).extend(item.pin(pin) for pin in block.nets[name])
            for part in block.parts:
                ref = item.refs[part.reference]
                if part.reference.startswith("#") != ref.startswith("#"):
                    raise ValueError("电源符号与实体位号不能互换。")
                parts.append(
                    dict(
                        part.model_dump(),
                        reference=ref,
                        at=item.point(part.at),
                        fields={name: item.point(at) for name, at in part.fields.items()},
                    )
                )
            for path in block.wires:
                wires.append(
                    [item.pin(node) if isinstance(node, str) else item.point(node) for node in path]
                )
            for label, location in block.labels.items():
                local_net = item.nets.get("/" + label)
                if not local_net or not local_net.startswith("/") or len(local_net) == 1:
                    raise ValueError(f"局部标签 {label} 缺少对应的原生网名。")
                points = location if isinstance(location, list) else [location]
                labels.setdefault(local_net[1:], []).extend(item.point(p) for p in points)
            notes.extend(
                note.model_copy(update={"at": item.point(note.at)}) for note in block.notes
            )
            stacked.update({item.pin(k): item.pin(v) for k, v in block.stacked.items()})
            floating.extend(item.pin(pin) for pin in block.no_connect)
        return Drawing.model_validate(
            dict(
                paper=self.paper,
                parts=parts,
                wires=wires,
                labels=labels,
                notes=notes,
                nets=nets,
                stacked=stacked,
                no_connect=floating,
            )
        )


def read_drawing(plan: Path) -> Drawing:
    """读取普通单页计划或包含模块的组合计划。

    Args:
        plan: UTF-8 JSON 绘图计划。

    Returns:
        经过端点检查的单页计划。
    """
    data = json.loads(plan.read_bytes())
    if isinstance(data, dict) and "blocks" in data:
        return Composition.model_validate(data).expand()
    return Drawing.model_validate(data)


def compose_drawing(plan: Path) -> dict[str, Any]:
    """预览展开后的位号、连线和验收网表。

    Args:
        plan: 普通绘图计划或模块组合计划的路径。

    Returns:
        可交给原生绘图流程的计划，图面和原生连接待核。
    """
    return {"status": "manual_review", "drawing": read_drawing(plan).model_dump(mode="json")}
