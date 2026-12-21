"""展开单页原理图中的可复用模块，保持原生绘图和回读使用同一份计划。"""

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from .adapters.kicad.author import Divider, Drawing, Note, TitleBlock, Zone
from .core import Name, Point, StrictModel


class Instance(StrictModel):
    """单个模块在图纸上的实例。

    Attributes:
        block: 本计划内模块名称。
        offset: 相对模块坐标的横纵平移量，单位为毫米。
        refs: 全部位号的显式映射，包含电源符号。
        nets: 全部原生网名的显式映射，局部网名保留前导斜杠。
        title: 可选的实例分区标题，填写时自动生成包裹该实例的虚线分区框。
        subtitle: 可选的分区说明文字，如供电轨或通信地址。
        frame: 为真时自动按模块外接范围生成虚线分区框。
        padding_mm: 自动成框时四周预留的毫米边距，默认 10 毫米。
    """

    block: Name
    offset: Point = (0, 0)
    refs: dict[Name, Name]
    nets: dict[Name, Name]
    title: str | None = None
    subtitle: str = ""
    frame: bool = False
    padding_mm: float = Field(default=10.0, ge=0)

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
        title_block: 组合图纸的标题栏与版本信息。
        blocks: 名称到普通绘图计划的映射。
        instances: 按绘图顺序排列的模块实例。
        zones: 组合图纸上额外声明的功能分区框。
        dividers: 组合图纸上额外声明的模块分隔线。
    """

    paper: Literal["A5", "A4", "A3"] = "A4"
    title_block: TitleBlock | None = None
    blocks: dict[Name, Drawing] = Field(min_length=1)
    instances: list[Instance] = Field(min_length=1)
    zones: list[Zone] = []
    dividers: list[Divider] = []

    def expand(self) -> Drawing:
        """平移所有图元，并通过显式同名网络合并模块端口。

        Returns:
            已重新校验位号、端点、分区边界和悬空标记的可绘制计划。

        Raises:
            ValueError: 模块缺失、位号映射不完整、标签无依据或电源网被重命名。
        """
        parts, wires = [], []
        notes: list[Note] = []
        zones: list[Zone] = []
        dividers: list[Divider] = []
        used_zones: set[str] = set()
        floating: list[str] = []
        stacked = {}
        labels: dict[str, list[Point]] = {}
        nets: dict[str, list[str]] = {}
        for index, item in enumerate(self.instances, 1):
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
            instance_points: list[Point] = []
            instance_refs: list[str] = []
            for part in block.parts:
                ref = item.refs[part.reference]
                if part.reference.startswith("#") != ref.startswith("#"):
                    raise ValueError("电源符号与实体位号不能互换。")
                located = item.point(part.at)
                instance_points.append(located)
                if not ref.startswith("#"):
                    instance_refs.append(ref)
                parts.append(
                    dict(
                        part.model_dump(),
                        reference=ref,
                        at=located,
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
                shifted = [item.point(p) for p in points]
                instance_points.extend(shifted)
                labels.setdefault(local_net[1:], []).extend(shifted)
            for note in block.notes:
                located = item.point(note.at)
                instance_points.append(located)
                notes.append(note.model_copy(update={"at": located}))
            for zone in block.zones:
                x1, y1, x2, y2 = zone.bounds
                p1, p2 = item.point((x1, y1)), item.point((x2, y2))
                name = zone.name if zone.name not in used_zones else f"{zone.name}_{index}"
                used_zones.add(name)
                zones.append(
                    zone.model_copy(
                        update={
                            "name": name,
                            "bounds": (p1[0], p1[1], p2[0], p2[1]),
                            "refs": [item.refs[ref] for ref in zone.refs],
                        }
                    )
                )
            for divider in block.dividers:
                dividers.append(
                    divider.model_copy(
                        update={"start": item.point(divider.start), "end": item.point(divider.end)}
                    )
                )
            if item.frame or item.title:
                xs = [pt[0] for pt in instance_points]
                ys = [pt[1] for pt in instance_points]
                pad = item.padding_mm
                base = item.block if item.block not in used_zones else f"{item.block}_{index}"
                used_zones.add(base)
                zones.append(
                    Zone(
                        name=base,
                        title=item.title or item.block,
                        subtitle=item.subtitle,
                        bounds=(
                            round(min(xs) - pad, 6),
                            round(min(ys) - pad, 6),
                            round(max(xs) + pad, 6),
                            round(max(ys) + pad, 6),
                        ),
                        refs=instance_refs,
                    )
                )
            stacked.update({item.pin(k): item.pin(v) for k, v in block.stacked.items()})
            floating.extend(item.pin(pin) for pin in block.no_connect)
        zones.extend(self.zones)
        dividers.extend(self.dividers)
        return Drawing.model_validate(
            dict(
                paper=self.paper,
                title_block=self.title_block,
                parts=parts,
                wires=wires,
                labels=labels,
                notes=notes,
                zones=zones,
                dividers=dividers,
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
