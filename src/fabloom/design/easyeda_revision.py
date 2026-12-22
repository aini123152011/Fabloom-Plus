"""调用嘉立创专业版编辑器，并按改版计划核对导出的基线和候选工程。"""

import math
from pathlib import Path
from typing import Any

from ..adapters.easyeda import INSTALL, Page, check_archive, read_archive
from ..adapters.easyeda.cli import invoke as invoke_easyeda
from ..adapters.easyeda.render import render_layers
from ..core.storage import publish_directory, write_json
from ..models.easyeda import Move, Revision, Via
from ..project import product_at, writer
from .workflow import DesignInputs, candidate_directory


def run_easyeda(project: Path, session: str, script: Path, timeout: int = 60) -> dict:
    """使用 lceda-pro 在指定会话执行可信的本地 JavaScript 并返回核验结果。

    Args:
        project: 嘉立创产品目录，运行期间使用工程写锁。
        session: 官方 CLI 返回的编辑器会话编号。
        script: 显式选择的 UTF-8 脚本，须核对目标文档并返回含 status 的对象。
        timeout: 等待执行的秒数，默认 60 秒。

    Returns:
        编辑器脚本的核验结果。

    Raises:
        ValueError: 工程类型、脚本或执行结果无效。
    """
    if product_at(project).eda != "easyeda":
        raise ValueError("需要嘉立创 EDA 专业版产品工程。")
    with writer(project):
        return invoke_easyeda(session, script.read_text(encoding="utf-8-sig"), timeout)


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
    paths = [manifest, plan]
    if candidate is not None:
        paths.extend([archive, candidate])
        if layers:
            paths.append(layers)
    inputs = DesignInputs(*paths)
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
    with candidate_directory(output) as stage:
        stage.mkdir()
        snapshots = []
        hashes = {}
        for item, name in ((archive, "source"), (candidate, "candidate")):
            snapshot = stage / f"{name}.epro2"
            fingerprint = inputs.copy(item, snapshot)
            hashes[name] = fingerprint
            if name == "source" and spec.expected_sha256 and fingerprint != spec.expected_sha256:
                raise ValueError("工程归档与改版基线不一致。")
            records = read_archive(snapshot, page, verify_contents=True)
            result = check_archive(page, records)
            if result["status"] != "manual_review":
                raise ValueError(f"{name} 的器件或焊盘与验收清单不符 {result}")
            write_json(stage / f"{name}-checks.json", result)
            snapshots.append(records)
        before, after = snapshots
        # 重铺铜允许实填结果改变，文字和过孔之外的连接、布局与布线必须符合基线。
        editable = {"SCH_PAGE.TEXT", "PCB.STRING", "PCB.VIA", "PCB.POURED"}
        fixed = (before.keys() | after.keys()) - editable
        changed = sorted(
            key
            for key in fixed
            if not key.startswith("SCH_SHEET.") and before.get(key, {}) != after.get(key, {})
        )
        if changed:
            raise ValueError(f"候选工程存在计划外图元变更 {changed}")
        for key, via in before["PCB.VIA"].items():
            if after["PCB.VIA"].get(key) != via:
                raise ValueError(f"既有过孔 {key} 发生计划外变更。")
        try:
            verify_texts(before["SCH_PAGE.TEXT"], after["SCH_PAGE.TEXT"], spec.schematic, True)
            verify_texts(before["PCB.STRING"], after["PCB.STRING"], spec.silk, False)
            verify_vias(archive_vias(before["PCB.VIA"]), archive_vias(after["PCB.VIA"]), spec.vias)
        except (KeyError, TypeError) as exc:
            raise ValueError("归档中的文字或过孔属性不完整。") from exc
        if layers:
            inputs.copy(layers, stage / "layers.zip")
            render_layers(stage)
        report = {
            "status": "manual_review",
            "operation": "verify_archive",
            "source_sha256": hashes["source"],
            "archive_sha256": hashes["candidate"],
            "evidence": str(output.resolve()),
            "added_vias": len(spec.vias),
            "moved_texts": len(spec.schematic) + len(spec.silk),
            "manual_review": [
                "请复核官方编辑器导出的制造网表、重铺铜、原生检查及原理图和双面板图。"
            ],
        }
        write_json(stage / "plan.json", spec.model_dump(mode="json", exclude_defaults=True))
        write_json(stage / "result.json", report)
        inputs.verify()
        publish_directory(stage, output)
    return report
