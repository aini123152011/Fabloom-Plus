"""按改版计划只读核查嘉立创专业版导出的基线和候选工程。"""

import math
import shutil
import tempfile
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

import resvg_py
from gerbonara import LayerStack
from gerbonara.utils import MM
from pydantic import Field, model_validator

from .adapters.easyeda import INSTALL, Page, check_archive, read_archive
from .adapters.kicad.author import Name, StrictModel
from .adapters.kicad.read import digest
from .project import publish_directory, write_json


class Move(StrictModel):
    """移动一处现有图元，要求文字和原位置同时吻合。

    Attributes:
        text: 原文字内容，区分大小写。
        before: 原坐标，原理图使用编辑器坐标，PCB 使用 mil。
        after: 目标坐标，单位同原坐标。
    """

    text: Name
    before: tuple[float, float]
    after: tuple[float, float]


class Via(StrictModel):
    """专业版通孔计划，原点与当前 PCB 文档一致。

    Attributes:
        net: 已通过原生引脚核对的网络名。
        x: 水平坐标，单位 mil，向右为正。
        y: 垂直坐标，单位 mil，向上为正。
        hole_diameter: 钻孔直径，单位 mil。
        diameter: 铜环外径，单位 mil。
    """

    net: Name
    x: float = Field(strict=True)
    y: float = Field(strict=True)
    hole_diameter: float = Field(gt=0, strict=True)
    diameter: float = Field(gt=0, strict=True)

    @model_validator(mode="after")
    def validate_ring(self) -> "Via":
        """检查通孔的有效铜环。

        Returns:
            通过几何检查的过孔。

        Raises:
            ValueError: 钻孔占满或超过焊盘外径。
        """
        if self.hole_diameter >= self.diameter:
            raise ValueError("过孔外径必须大于钻孔直径。")
        return self


class Revision(StrictModel):
    """专业版改版计划，图元按原生编号索引。

    Attributes:
        project: 独立副本的名称前缀。
        schematic: 原理图自由文字位置。
        silk: 板面丝印位置。
        vias: 新增的通孔，按网络、坐标与几何尺寸验收。
        expected_sha256: 可选的基线归档指纹。
    """

    project: str = Field(pattern=r"^[\w -]{1,60}$")
    schematic: dict[Name, Move] = {}
    silk: dict[Name, Move] = {}
    vias: list[Via] = []
    expected_sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_moves(self) -> "Revision":
        """排除空计划和原地移动。

        Returns:
            含有效位移的计划。

        Raises:
            ValueError: 缺少有效操作。
        """
        moves = [*self.schematic.values(), *self.silk.values()]
        if not (moves or self.vias) or any(m.before == m.after for m in moves):
            raise ValueError("请指定新增过孔或有实际位移的原理图文字、PCB 丝印。")
        if len({(v.x, v.y) for v in self.vias}) != len(self.vias):
            raise ValueError("计划中的过孔位置重复。")
        return self


def verify_archive(path: Path) -> None:
    """核对原生专业版压缩包的工程清单和数据完整性。

    Args:
        path: 专业版工程归档路径。

    Raises:
        ValueError: 压缩包损坏或缺少工程数据。
    """
    try:
        with ZipFile(path) as files:
            names = files.namelist()
            if (
                files.testzip()
                or "project2.json" not in names
                or not any(n.endswith(".epru") for n in names)
            ):
                raise ValueError("专业版归档缺少完整的工程数据。")
    except BadZipFile as exc:
        raise ValueError("专业版归档损坏。") from exc


def verify_moves(texts: dict[str, dict], moves: dict[str, Move], saved: bool) -> None:
    """按图元真实编号逐项核对文字和位置。

    Args:
        texts: 实际原生图元属性。
        moves: 本次改版计划。
        saved: 候选归档核对目标位置，基线归档核对原位置。

    Raises:
        ValueError: 图元缺失、文字变化或位置超出原生舍入误差。
    """
    for key, move in moves.items():
        obj = texts.get(key, {})
        point = move.after if saved else move.before
        if (
            obj.get("content", obj.get("text")) != move.text
            or math.dist((obj["x"], obj["y"]), point) > 0.0002
        ):
            raise ValueError(f"图元 {key} 文字或位置与计划不符，预期 {point}。")


def verify_via(actual: dict, expected: dict) -> None:
    """比对网络、坐标、孔径和铜环外径，容差为原生坐标末位的两倍。

    Args:
        actual: 候选工程的过孔属性。
        expected: 原始清单或新增过孔的预期参数。

    Raises:
        ValueError: 网络、锁定状态或任一几何量超差。
    """
    if (
        actual.get("net") != expected["net"]
        or ("locked" in expected and actual.get("locked") != expected["locked"])
        or any(
            not math.isclose(actual[k], expected[k], rel_tol=0, abs_tol=0.0002)
            for k in ("x", "y", "holeDiameter", "diameter")
        )
    ):
        raise ValueError(f"过孔 {actual.get('primitiveId')} 的网络、位置、孔径或锁定状态发生变化。")


def render_layers(output: Path) -> None:
    """按制造板框范围渲染双面铜、阻焊窗、丝印和钻孔。

    Args:
        output: 含专业版 Gerber 压缩包的工程证据目录。

    Raises:
        ValueError: 缺少必要制造层或无有效板框。
    """
    # 官方制造包还带有说明和飞针数据，逐层识别时仅传入 Gerber 和钻孔文件。
    try:
        with ZipFile(output / "layers.zip") as archive, tempfile.TemporaryDirectory() as tmp:
            for item in archive.infolist():
                name = Path(item.filename).name
                suffix = Path(name).suffix.lower()
                if item.is_dir() or not (
                    suffix.startswith(".g") or suffix in {".drl", ".xln", ".exc"}
                ):
                    continue
                target = Path(tmp) / name
                if target.exists():
                    raise ValueError(f"制造包内存在重名图层 {name}。")
                target.write_bytes(archive.read(item))
            if not any(Path(tmp).iterdir()):
                raise ValueError("制造包缺少 Gerber 和钻孔文件。")
            stack = LayerStack.open_dir(Path(tmp))
    except BadZipFile as exc:
        raise ValueError("制造压缩包损坏。") from exc
    layers = stack.graphic_layers
    if ("mechanical", "outline") not in layers:
        raise ValueError("制造包缺少板框。")
    outline = layers["mechanical", "outline"]
    (left, bottom), (right, top) = outline.bounding_box(MM)
    width, height = right - left, top - bottom
    if width <= 0 or height <= 0:
        raise ValueError("板框尺寸异常。")
    for side, name in (("top", "front"), ("bottom", "back")):
        shapes: list[str] = []
        for layer, fg, bg in (
            ("copper", "#207767", "#082f35"),
            ("mask", "#f1c96e", "#207767"),
            ("silk", "#ffffff", "#207767"),
        ):
            if (side, layer) not in layers:
                if layer == "silk":
                    continue
                raise ValueError(f"缺少 {side} {layer} 制造层。")
            for obj in layers[side, layer].objects:
                shapes.extend(str(p.to_svg(fg=fg, bg=bg)) for p in obj.to_primitives(unit=MM))
        for source in [outline, *stack.drill_layers]:
            color = "#97adc1" if source is outline else "#03090d"
            for obj in source.objects:
                shapes.extend(
                    str(p.to_svg(fg=color, bg="#082f35")) for p in obj.to_primitives(unit=MM)
                )
        x, direction = (-left, 1) if side == "top" else (right, -1)
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-1 -1 {width + 2} {height + 2}">'
            f'<rect width="{width}" height="{height}" fill="#082f35"/>'
            f'<g transform="translate({x} {top}) scale({direction} -1)">'
            + "".join(shapes)
            + "</g></svg>"
        )
        (output / f"{name}.png").write_bytes(resvg_py.svg_to_bytes(svg_string=svg, width=1800))


def verify_texts(before: dict, after: dict, moves: dict[str, Move], schematic: bool) -> None:
    """核验原生文字的增删、位置及其他属性。

    Args:
        before: 基线归档中的文字。
        after: 官方编辑器保存的候选文字。
        moves: 按原生编号索引的计划。
        schematic: 原理图纵坐标与编辑器显示方向相反，PCB 使用原生 mil。

    Raises:
        ValueError: 图元缺失、位置不符或发生计划外改动。
    """
    if before.keys() != after.keys():
        raise ValueError("归档出现计划外的文字增删。")
    for records, saved in ((before, False), (after, True)):
        texts = {
            key: {"text": row["value"], "x": row["x"], "y": -row["y"]} if schematic else row
            for key, row in records.items()
        }
        verify_moves(texts, moves, saved)
    for key, row in before.items():
        ignored = {"x", "y"} if key in moves else set()
        if any(row.get(k) != after[key].get(k) for k in (row.keys() | after[key].keys()) - ignored):
            raise ValueError(f"文字 {key} 发生计划外属性变化。")


def archive_vias(records: dict[str, dict]) -> dict[str, dict]:
    """提取原生过孔的精确几何量和网络。

    Args:
        records: PCB 过孔图元。

    Returns:
        按编号索引的过孔清单，尺寸和坐标单位为 mil。
    """
    return {
        key: {
            "primitiveId": key,
            "x": row["centerX"],
            "y": row["centerY"],
            "net": row["netName"],
            "diameter": row["viaDiameter"],
            "holeDiameter": row["holeDiameter"],
            "locked": row["locked"],
        }
        for key, row in records.items()
    }


def verify_vias(before: dict, after: dict, vias: list[Via]) -> None:
    """核对既有过孔和计划新增孔，检查铜环间距及计划外增删。

    Args:
        before: 基线过孔清单。
        after: 候选过孔清单。
        vias: 新增通孔计划，尺寸和坐标单位为 mil。

    Raises:
        ValueError: 过孔增删、网络或几何量与计划不符，或铜环相交。
    """
    if not before.keys() <= after.keys() or len(after) != len(before) + len(vias):
        raise ValueError("归档过孔清单存在计划外增删。")
    for key, row in before.items():
        verify_via(after[key], row)
    added = {key: after[key] for key in after.keys() - before.keys()}
    rings = [(row["x"], row["y"], row["diameter"]) for row in before.values()]
    for via in vias:
        if any(math.hypot(via.x - x, via.y - y) <= (via.diameter + d) / 2 for x, y, d in rings):
            raise ValueError("新增过孔与已有过孔或计划中的铜环相交。")
        rings.append((via.x, via.y, via.diameter))
        matches = [
            key
            for key, row in added.items()
            if math.hypot(row["x"] - via.x, row["y"] - via.y) <= 0.0002
        ]
        if len(matches) != 1:
            raise ValueError(f"无法唯一定位新增过孔 {via.x}, {via.y}。")
        verify_via(
            added.pop(matches[0]),
            {
                "x": via.x,
                "y": via.y,
                "net": via.net,
                "holeDiameter": via.hole_diameter,
                "diameter": via.diameter,
            },
        )


def revise_easyeda(
    manifest: Path,
    archive: Path,
    plan: Path,
    output: Path,
    candidate: Path | None = None,
    layers: Path | None = None,
) -> dict[str, Any]:
    """验收在嘉立创官方编辑器内改版的独立副本并保存对比证据。

    Args:
        manifest: 原工程的逐脚预期清单。
        archive: 已保存的专业版基线归档。
        plan: 文字、丝印位置及新增过孔计划。
        output: 尚未创建的独立证据目录。
        candidate: 官方编辑器导出的改版归档，省略时返回操作指引。
        layers: 可选的候选 Gerber 压缩包，用于渲染双面图。

    Returns:
        原生归档指纹、图元核对结果和待完成的原生检查。

    Raises:
        ValueError: 输入、归档或实际改动与计划不符。
        FileExistsError: 输出目录已存在。
    """
    page = Page.model_validate_json(manifest.read_bytes())
    spec = Revision.model_validate_json(plan.read_bytes())
    if not page.board or any(via.net not in page.pins.values() for via in spec.vias):
        raise ValueError("需要指定 PCB，且过孔网络必须出现在预期引脚清单中。")
    if candidate is None:
        return {
            "status": "missing",
            "install": INSTALL,
            "reason": "请在官方编辑器中将基线另存为独立工程，按计划修改、重铺铜并保存重载，导出 .epro2 后用 --candidate 指定文件。",
        }
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "evidence"
        stage.mkdir()
        snapshots = []
        for item, name in ((archive, "source"), (candidate, "candidate")):
            snapshot = stage / f"{name}.epro2"
            shutil.copyfile(item, snapshot)
            verify_archive(snapshot)
            fingerprint = digest(snapshot)
            if name == "source" and spec.expected_sha256 and fingerprint != spec.expected_sha256:
                raise ValueError("工程归档与改版基线不一致。")
            records = read_archive(snapshot, page)
            result = check_archive(page, records)
            if result["status"] != "manual_review":
                raise ValueError(f"{name} 的器件或焊盘与验收清单不符 {result}")
            write_json(stage / f"{name}-checks.json", result)
            snapshots.append(records)
        before, after = snapshots
        try:
            verify_texts(before["SCH_PAGE.TEXT"], after["SCH_PAGE.TEXT"], spec.schematic, True)
            verify_texts(before["PCB.STRING"], after["PCB.STRING"], spec.silk, False)
            verify_vias(archive_vias(before["PCB.VIA"]), archive_vias(after["PCB.VIA"]), spec.vias)
        except (KeyError, TypeError) as exc:
            raise ValueError("归档中的文字或过孔属性不完整。") from exc
        if layers:
            shutil.copyfile(layers, stage / "layers.zip")
            render_layers(stage)
        report = {
            "status": "manual_review",
            "source_sha256": digest(stage / "source.epro2"),
            "archive_sha256": digest(stage / "candidate.epro2"),
            "evidence": str(output.resolve()),
            "added_vias": len(spec.vias),
            "moved_texts": len(spec.schematic) + len(spec.silk),
            "manual_review": [
                "请复核官方编辑器导出的制造网表、重铺铜、原生检查及原理图和双面板图。"
            ],
        }
        write_json(stage / "plan.json", spec.model_dump(mode="json", exclude_defaults=True))
        write_json(stage / "result.json", report)
        publish_directory(stage, output)
    return report
