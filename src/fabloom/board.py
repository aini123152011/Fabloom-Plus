"""在独立候选工程中执行可重复的 KiCad 布局和增量改版。"""

import json
import math
import os
import shutil
import subprocess
import tempfile
from collections import Counter
from itertools import pairwise, product
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator

from .adapters.kicad import executable
from .adapters.kicad.author import Name, StrictModel
from .adapters.kicad.read import digest, native_check, render
from .checks import Mechanical, review_design
from .project import (
    compare_design,
    fingerprints,
    inspect_design,
    publish_directory,
    snapshot,
    sources,
    write_json,
    writer,
)

XY = tuple[float, float]


class Placement(StrictModel):
    """顶面器件定位约束，单位为毫米。

    Attributes:
        at: 相对板框左上角或父器件原点的坐标，右下为正。
        relative_to: 依赖的位号，默认相对板框。
        angle: 逆时针角度，省略时保留原始方向。
        label: 相对器件原点的位号偏移，仅用于显式调整位号。
        alternatives: 初次布局时允许尝试的备选偏移，单位与 at 相同。
    """

    at: XY
    relative_to: Name | None = None
    angle: float | None = None
    label: XY | None = None
    alternatives: list[XY] = []


class Trace(StrictModel):
    """通过引脚或控制点限定的单层连接。

    Attributes:
        net: 原生网名。
        nodes: 顺序经过的位号.焊盘号或相对板框的毫米坐标。
        width_mm: 线宽，默认 0.20 毫米。
        side: 走线面，默认顶面。
        clearance_mm: 可选异网铜净距，单位为毫米。指定后逐段搜索避障路径。
    """

    net: Name
    nodes: list[Name | XY] = Field(min_length=2)
    width_mm: float = Field(default=0.2, gt=0)
    side: Literal["front", "back"] = "front"
    clearance_mm: float | None = Field(default=None, gt=0)


class Mark(StrictModel):
    """新增的顶层丝印。

    Attributes:
        text: 标注内容。
        at: 相对板框左上角的中心坐标，单位为毫米。
    """

    text: Name
    at: XY


class BoardPlan(StrictModel):
    """从空板创建或对原生 PCB 局部改版的计划。

    Attributes:
        create: 是否在已同步的空板上创建板框。
        radius_mm: 新板圆角半径，单位为毫米。
        place: 目标位号、布局及文字位置。
        traces: 新增的连接路径，拐点由实际焊盘位置确定。
        vias: 各网的通孔位置，默认孔径 0.30 毫米。
        plane: 新板底层整面覆铜的网名。
        inner_planes: 新建四层板时依次给出内层参考地和电源网名。
        marks: 新增丝印。
        expected_sha256: 可选的原板摘要，用于拒绝过期计划。
    """

    create: bool = False
    radius_mm: float = Field(default=1.5, gt=0)
    place: dict[Name, Placement] = {}
    traces: list[Trace] = []
    vias: dict[Name, list[XY]] = {}
    plane: Name | None = None
    inner_planes: tuple[Name, Name] | None = None
    marks: list[Mark] = []
    expected_sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def check_scope(self) -> "BoardPlan":
        """限制板框和整板覆铜的创建时机。

        Returns:
            具备具体操作的改版计划。

        Raises:
            ValueError: 空计划或向已有板添加整面地铜。
        """
        if not any((self.place, self.traces, self.vias, self.marks)):
            raise ValueError("计划中缺少布局或布线操作。")
        if (self.plane or self.inner_planes) and not self.create:
            raise ValueError("整面覆铜仅用于初次布局。")
        if self.inner_planes and self.inner_planes[0] == self.inner_planes[1]:
            raise ValueError("两个内层需分别指定参考地和电源。")
        if any(p.alternatives for p in self.place.values()) and (
            not self.create or not self.traces
        ):
            raise ValueError("备选位置仅用于已声明走线的初次布局。")
        return self


def resolve_positions(plan: BoardPlan, design: dict, size: Mechanical) -> dict[str, XY]:
    """按父器件依赖顺序求解布局，并核对焊盘网络。

    Args:
        plan: 已校验的布局计划。
        design: 原生板图回读结果。
        size: 板框和机械定位要求。

    Returns:
        本次写入的板框相对位置，单位为毫米。

    Raises:
        ValueError: 引脚接错、初始板状态不符、定位循环或坐标越界。
    """
    width, height = size.width_mm, size.height_mm
    if not width or not height:
        raise ValueError("布局需要在机械契约中指定板宽和板高。")
    parts = design["footprints"]
    if not parts:
        raise ValueError("请先由原理图同步封装。")
    if plan.create:
        if size.inner_planes and size.inner_planes != plan.inner_planes:
            raise ValueError("内层网络或层序与机械契约不符。")
        if plan.inner_planes and not set(plan.inner_planes) <= set(design["pads"].values()):
            raise ValueError("内层网络未连接到原生焊盘。")
        if design["mechanical"] or design["tracks"] or design["zones"] or design["vias"]:
            raise ValueError("创建板框需要已同步的空白板。")
        if plan.place.keys() != parts.keys() or 2 * plan.radius_mm >= min(width, height):
            raise ValueError("新板须定位全部器件，圆角直径须小于短边。")
    elif not design["mechanical"] or "width_mm" not in design["mechanical"]:
        raise ValueError("局部改版需要可定位的矩形或圆角矩形板框。")
    for trace in plan.traces:
        for node in trace.nodes:
            if isinstance(node, str) and design["pads"].get(node) != trace.net:
                raise ValueError(f"焊盘 {node} 与网络 {trace.net} 不符。")
    fixed = {
        ref: fp["board_mm"]
        for ref, fp in parts.items()
        if ref not in plan.place and "board_mm" in fp
    }
    positions: dict[str, XY] = {}
    pending = dict(plan.place)
    while pending:
        count = len(pending)
        for ref, item in list(pending.items()):
            if ref not in parts:
                raise ValueError(f"未知位号 {ref}")
            parent = item.relative_to
            if parent and parent not in fixed and parent not in positions:
                continue
            base = (positions.get(parent) or fixed[parent]) if parent else (0, 0)
            x, y = (round(a + b, 6) for a, b in zip(base, item.at, strict=True))
            if not (0 <= x <= width and 0 <= y <= height):
                raise ValueError(f"{ref} 器件原点超出板框。")
            positions[ref] = (x, y)
            del pending[ref]
        if count == len(pending):
            raise ValueError(f"相对定位存在循环或未知父器件 {sorted(pending)}")
    return positions


def choose_positions(plan: BoardPlan, design: dict, size: Mechanical) -> tuple[dict[str, XY], dict]:
    """在给定备选范围内按焊盘之间的八方向最短路径筛选布局。

    Args:
        plan: 初次布局或普通改版计划。
        design: 已同步的原生板数据。
        size: 板框尺寸和固定锚点。

    Returns:
        选定的位置和估算布线长度，未声明备选时诊断为空。

    Raises:
        ValueError: 组合超过 256、端点有歧义或所有候选均无效。
    """
    base = resolve_positions(plan, design, size)
    choices = {ref: [p.at, *p.alternatives] for ref, p in plan.place.items() if p.alternatives}
    if not choices:
        return base, {}
    for ref, anchor in size.anchors.items():
        if ref not in base or math.dist(base[ref], (anchor.x_mm, anchor.y_mm)) > 1e-5:
            raise ValueError(f"{ref} 初始位置与机械契约的固定锚点不符。")
    count = math.prod(map(len, choices.values()))
    if count > 256:
        raise ValueError("布局组合超过 256 种，请缩小位置范围。")
    offsets: dict[str, XY] = {}
    for trace in plan.traces:
        for pin in trace.nodes:
            if not isinstance(pin, str) or pin in offsets:
                continue
            centers = design["pad_centers_mm"].get(pin, [])
            ref = pin.partition(".")[0]
            at = design["footprints"][ref]["at"]
            if len(centers) != 1 or len(at) < 2:
                raise ValueError(f"{pin} 缺少唯一的原生焊盘坐标。")
            dx, dy = centers[0][0] - at[0], centers[0][1] - at[1]
            angle = plan.place[ref].angle
            delta = (
                math.radians((at[2] if len(at) > 2 else 0) - angle) if angle is not None else 0.0
            )
            offsets[pin] = (
                dx * math.cos(delta) - dy * math.sin(delta),
                dx * math.sin(delta) + dy * math.cos(delta),
            )
    selected: dict[str, XY] = {}
    best = math.inf
    trial = plan.model_copy(deep=True)
    for values in product(*choices.values()):
        for ref, value in zip(choices, values, strict=True):
            trial.place[ref].at = value
        try:
            positions = resolve_positions(trial, design, size)
        except ValueError:
            # 基线已检查定位依赖与网名，偏移后可能有子器件越出板框。
            continue
        if any(positions[ref] != base[ref] for ref in size.anchors if ref in positions):
            continue
        if len(set(positions.values())) != len(positions):
            continue
        length = 0.0
        for trace in plan.traces:
            points = []
            for node in trace.nodes:
                if isinstance(node, str):
                    x, y = positions[node.partition(".")[0]]
                    dx, dy = offsets[node]
                    points.append((x + dx, y + dy))
                else:
                    points.append(node)
            for first, last in pairwise(points):
                short, long = sorted((abs(first[0] - last[0]), abs(first[1] - last[1])))
                length += long + (math.sqrt(2) - 1) * short
        if length < best - 1e-6:
            best, selected = length, positions
    if not selected:
        raise ValueError("所有布局候选均越界、重合或影响固定锚点。")
    return selected, {
        "combinations": count,
        "estimated_length_mm": round(best, 6),
        "positions": selected,
    }


def edit_board(board: Path, payload: dict) -> dict:
    """由 KiCad 自带的 Python 在候选目录中写入和重载 PCB。

    Args:
        board: 候选板绝对路径。
        payload: 已求解的布局计划及重试策略。

    Returns:
        回读位置以及自动修正的走线段数。

    Raises:
        ValueError: 缺少原生解释器、写入失败或超时。
    """
    python = Path(os.getenv("KICAD_PYTHON", str(executable().with_name("python.exe"))))
    if not python.is_file():
        raise ValueError("请将 KICAD_PYTHON 指向包含 pcbnew 的解释器。")
    worker = Path(__file__).parent / "adapters/kicad/pcb_worker.py"
    try:
        result = subprocess.run(
            [python, "-X", "utf8", worker, board],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            encoding="utf8",
            errors="replace",
            timeout=120,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("KiCad 写入候选板超时。") from exc
    if result.returncode:
        raise ValueError(f"KiCad 写入失败，{result.stderr.strip().splitlines()[-1:]}")
    return json.loads(result.stdout)


def revise_board(project: Path, plan: Path, output: Path) -> dict[str, Any]:
    """按计划布局或局部改版，生成带快照、差异、原生报告和图面的独立候选工程。

    Args:
        project: 已同步 PCB 的源产品目录。
        plan: JSON 布局或局部改版计划。
        output: 源工程之外、尚不存在的候选目录。

    Returns:
        快照标识、尝试次数和待复核结果，失败的候选仅保存在源工程审查目录。

    Raises:
        ValueError: 源文件改变、计划无效、越界或依赖工具失败。
    """
    project, output = project.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(project):
        raise ValueError("请使用源产品之外的新目录。")
    spec = BoardPlan.model_validate_json(plan.read_bytes())
    base = snapshot(project)["snapshot"]
    output.parent.mkdir(parents=True, exist_ok=True)
    with writer(project), tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        original = inspect_design(project)
        board = original["board"]
        snap = project / "audit/snapshots" / base
        if not board or not original["schematic"] or fingerprints(snap) != original["files"]:
            raise ValueError("源板缺失或快照已过期。")
        if spec.expected_sha256 and spec.expected_sha256 != board["sha256"]:
            raise ValueError("计划引用的原板版本已过期。")
        mechanical = project / "contracts/mechanical.json"
        mechanical_hash = digest(mechanical)
        size = Mechanical.model_validate_json(mechanical.read_bytes())
        positions, optimization = choose_positions(spec, board, size)
        if spec.inner_planes:
            size.inner_planes = spec.inner_planes
        origin = (100.0, 70.0)
        if not spec.create:
            # KiCad 的图形外接框含半个描边宽度，契约则以板框中心线为准。
            anchor = next(iter(board["footprints"].values()))
            origin = (
                anchor["at"][0] - anchor["board_mm"][0],
                anchor["at"][1] - anchor["board_mm"][1],
            )
        stage = Path(tmp) / "candidate"
        # 旧的制造文件、实测证据和机械成品都属于基线，避免混入本次候选。
        excluded = shutil.ignore_patterns(
            "audit",
            "production",
            "easyeda",
            ".fabloom.lock",
            "__pycache__",
            ".mcp-backups",
            "*.kicad_prl",
            "*.lck",
            "*.stl",
            "*.step",
        )
        shutil.copytree(project, stage, ignore=excluded)
        shutil.copytree(snap, stage / "audit/snapshots" / base)
        audit = stage / "audit/revision"
        audit.mkdir()
        write_json(audit / "plan.json", spec.model_dump(mode="json", exclude_defaults=True))
        sheet, target = sources(stage)
        if fingerprints(stage) != original["files"]:
            raise ValueError("暂存工程与原生快照不一致。")
        for ref, (x, y) in positions.items():
            if ref in size.anchors:
                size.anchors[ref].x_mm = x
                size.anchors[ref].y_mm = y
        (stage / "contracts/mechanical.json").write_text(
            size.model_dump_json(indent=2, exclude_none=True) + "\n", encoding="utf8"
        )
        erc = native_check(sheet)
        if erc["status"] != "pass":
            raise ValueError(f"请先修正原理图 {erc['issues']}")
        results = []
        for reverse in (False, True):
            if reverse:
                shutil.copy2(snap / "hardware" / target.name, target)
            edit = edit_board(
                target,
                dict(
                    spec.model_dump(),
                    origin=origin,
                    positions=positions,
                    width=size.width_mm,
                    height=size.height_mm,
                    reverse=reverse,
                ),
            )
            after, checks = review_design(stage)
            layout = checks["layout"]
            if edit.get("silk_via_conflicts"):
                layout["status"] = "fail"
                layout["silk_via_conflicts"] = edit["silk_via_conflicts"]
            contracts = checks["contracts"]
            connection = checks["connectivity"]
            expected_vias = Counter((v["net"], *v["at"]) for v in board["vias"])
            for name, points in spec.vias.items():
                expected_vias.update(
                    (name, round(origin[0] + x, 6), round(origin[1] + y, 6)) for x, y in points
                )
            actual_vias = Counter((v["net"], *v["at"]) for v in after["board"]["vias"])
            if expected_vias != actual_vias:
                # KiCad 建立连通性时可能把搭到异网导线的过孔自动改网。
                layout["status"] = "fail"
                layout["via_mismatch"] = {
                    "missing": list((expected_vias - actual_vias).elements()),
                    "extra": list((actual_vias - expected_vias).elements()),
                }
            expected_files = {
                **original["files"],
                f"hardware/{target.name}": after["board"]["sha256"],
            }
            saved = after["board"]["footprints"]
            displaced = [
                ref
                for ref, fp in board["footprints"].items()
                if ref not in saved
                or (ref not in positions and fp != saved[ref])
                or (ref in positions and saved[ref].get("board_mm") != list(positions[ref]))
            ]
            if after["files"] != expected_files:
                extra = sorted(
                    path
                    for path in expected_files.keys() | after["files"].keys()
                    if after["files"].get(path) != expected_files.get(path)
                )
                raise ValueError(f"发生计划外原生文件变更 {extra}")
            if (
                displaced
                or saved.keys() != board["footprints"].keys()
                or after["schematic"] != original["schematic"]
                or after["board"]["pads"] != board["pads"]
            ):
                raise ValueError(f"发生计划外封装或网表变更 {displaced}")
            passed = all(
                r["status"] in ("pass", "manual_review") for r in (layout, contracts, connection)
            )
            results.append(
                dict(edit=edit, layout=layout, contracts=contracts, connectivity=connection)
            )
            write_json(audit / f"attempt-{len(results)}.json", results[-1])
            if passed or not edit["bends"] or reverse:
                break
            shutil.copy2(target, audit / "attempt-1.kicad_pcb")
        delta = compare_design(stage, base)
        write_json(audit / "difference.json", delta)
        write_json(audit / "erc.json", erc)
        sides = ["schematic", "front", "back"]
        if len(after["board"]["copper_layers"]) == 4:
            sides.extend(["inner1", "inner2"])
        for side in sides:
            render(sheet if side == "schematic" else target, audit / side, side)
        if fingerprints(project) != original["files"] or digest(mechanical) != mechanical_hash:
            raise ValueError("改版期间源工程发生变化。")
        result = {
            "status": "manual_review" if passed else "fail",
            "attempts": len(results),
            "snapshot": base,
            "changes": sorted(delta["changes"]),
            **({"optimization": optimization} if optimization else {}),
            "files": fingerprints(stage),
        }
        write_json(audit / "result.json", result)
        if not passed:
            failed = project / "audit" / f"failed-{base}"
            shutil.copytree(stage, failed)
            return {**result, "evidence": str(failed / "audit/revision")}
        publish_directory(stage, output)
        return {**result, "output": str(output), "evidence": str(output / "audit/revision")}
