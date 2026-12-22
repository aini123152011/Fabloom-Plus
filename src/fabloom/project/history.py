"""保存原生工程快照，校验文件摘要并比较版本间的变化。"""

import json
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..core.storage import publish_directory, write_json, writer
from .context import backend_at, fingerprints, inspect_design, product_at, read_design


def snapshot(project: Path) -> dict:
    """冻结当前工程的原生证据与对应文件，供后续改版比较。

    Args:
        project: 产品根目录。

    Returns:
        快照标识及清单路径。

    Raises:
        ValueError: 没有原生设计或复制时文件发生变化。
    """
    with writer(project):
        design = inspect_design(project)
        if (
            not design["schematic"]
            and not design["board"]
            and not (
                product_at(project).eda == "easyeda"
                and any(name.endswith((".esch2", ".epcb2", ".epro2")) for name in design["files"])
            )
        ):
            raise ValueError("没有可保存的原生设计。")
        bucket = project / "audit/snapshots"
        bucket.mkdir(parents=True, exist_ok=True)
        key = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:8]
        with tempfile.TemporaryDirectory(dir=bucket) as tmp:
            stage = Path(tmp) / "capture"
            for rel in design["files"]:
                target = stage / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(project / rel, target)
            if fingerprints(stage) != design["files"] or fingerprints(project) != design["files"]:
                raise ValueError("创建快照时磁盘内容发生变化。")
            write_json(stage / "design.json", design)
            publish_directory(stage, bucket / key)
    return {"snapshot": key, "path": str((bucket / key / "design.json").resolve())}


def compare_design(project: Path, snapshot_id: str) -> dict[str, Any]:
    """比较指定快照与当前原生设计的器件、网络和几何变化。

    Args:
        project: 产品根目录。
        snapshot_id: snapshot 命令返回的快照标识。

    Returns:
        文件指纹和各变更项的前后值，空值代表新增或移除。

    Raises:
        ValueError: 快照标识无效、工程不匹配或证据损坏。
    """
    changes, _, _ = snapshot_diff(project, snapshot_id)
    return {"snapshot": snapshot_id, "changes": changes}


def snapshot_diff(
    project: Path, snapshot_id: str, *, reviewed: dict | None = None
) -> tuple[dict, dict, dict]:
    """回读一次原生设计，供差异清单和跨模块追溯共享。

    Args:
        project: 当前产品目录。
        snapshot_id: 待核验的原生快照编号。
        reviewed: 同一候选工程刚完成复核的回读结果，默认从原生文件重新采集。

    Returns:
        逐项差异、已核验的历史设计和当前设计。

    Raises:
        ValueError: 快照标识无效、工程不匹配或证据损坏。
    """
    if not snapshot_id or not snapshot_id.replace("-", "").isalnum():
        raise ValueError("快照标识无效。")
    folder = project / "audit/snapshots" / snapshot_id
    before = json.loads((folder / "design.json").read_bytes())
    backend = backend_at(project)
    files = fingerprints(project)
    if reviewed is None:
        after = read_design(backend, files, include_fills=False)
    else:
        if reviewed["product"] != backend.name or reviewed["files"] != files:
            raise ValueError("候选工程在复核后发生变化。")
        after = reviewed
    if before["product"] != after["product"] or fingerprints(folder) != before["files"]:
        raise ValueError("快照和当前工程不匹配或原生证据已被改动。")
    backend.upgrade_snapshot(folder, before)
    return _changes(before, after), before, after


def _changes(before: dict, after: dict) -> dict:
    """比较两次回读，忽略图元重排和按需加载的几何明细。

    Args:
        before: 已核实文件指纹的历史快照。
        after: 当前工程的原生回读结果。

    Returns:
        按字段路径索引的前后值。
    """
    changes = {}
    for section in ("files", "schematic", "board"):
        old, new = before[section] or {}, after[section] or {}
        for key in sorted(old.keys() | new.keys()):
            # 实填铜多边形按需展开，快照以板文件指纹和铜区轮廓追踪变更。
            if section == "board" and key in ("capabilities", "geometry_issues", "filled_copper"):
                continue
            left, right = old.get(key), new.get(key)
            # KiCad 保存时可能重排对象。排序后逐个比较，重复的同形图元仍参与计数。
            if (
                section == "board"
                and key in ("tracks", "vias", "zones")
                and isinstance(left, list)
                and isinstance(right, list)
            ):
                left = sorted(left, key=lambda obj: json.dumps(obj, sort_keys=True))
                right = sorted(right, key=lambda obj: json.dumps(obj, sort_keys=True))
            if left == right or key == "sha256":
                continue
            path = f"{section}.{key}"
            if isinstance(left, dict) and isinstance(right, dict):
                for item in sorted(left.keys() | right.keys()):
                    if left.get(item) != right.get(item):
                        changes[f"{path}.{item}"] = {
                            "before": left.get(item),
                            "after": right.get(item),
                        }
            else:
                changes[path] = {"before": left, "after": right}
    return changes
