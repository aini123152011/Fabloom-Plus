"""把交接文件和原生快照的差异追溯到契约、采购位号和需要复查的阶段。"""

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from ..models import Mechanical, PinMap
from ..project import Product
from ..project.history import snapshot_diff
from ..project.scope import active_modules, stage_allowed
from ..project.tasks import Task
from ..sourcing.catalog import Catalog
from .stages import STAGES, canonical_stage, stage_contracts

_FILE_STAGES = {
    "product.json": ("design", "acceptance"),
    "spec.md": ("design", "acceptance"),
    "architecture.md": ("design", "contracts"),
    "decisions.md": ("design",),
    "qualification.json": ("acceptance",),
    "sourcing.json": ("sourcing",),
    "contracts/cost.json": ("sourcing",),
    "contracts/pinmap.json": ("pinmux", "electrical", "schematic", "pcb", "firmware"),
    "contracts/mechanical.json": ("contracts", "pcb", "enclosure", "manufacturing"),
    "contracts/constraints.json": ("electrical", "pcb", "simulation"),
    "contracts/protocol.md": ("firmware", "software", "contracts"),
    "contracts/easyeda.json": ("schematic", "pcb", "sourcing"),
}
_DIRECTORY_STAGES = {
    "contracts": ("contracts",),
    "firmware": ("firmware", "acceptance"),
    "enclosure": ("enclosure", "acceptance"),
    "software": ("software", "acceptance"),
    "simulation": ("simulation",),
    "datasheets": ("electrical", "sourcing"),
    "production": ("manufacturing", "acceptance"),
    "easyeda": ("manufacturing",),
}


def _file_stages(name: str, task: Task | None) -> tuple[str, ...]:
    """按已知的工程路径推导复查范围，保留未识别的改动。

    Args:
        name: 产品相对路径。
        task: 交接基线所属任务，独立原生快照时为空。

    Returns:
        文件内容可能影响的阶段。
    """
    folder = name.partition("/")[0]
    if folder == "tasks" and task and (stage := canonical_stage(task.stage)) in STAGES:
        return (stage,)
    if folder == "hardware":
        if name.endswith((".epcb2", ".kicad_pcb", ".kicad_mod", ".kicad_dru")):
            return ("pcb", "enclosure", "manufacturing")
        return ("schematic", "electrical", "pinmux", "pcb", "firmware", "sourcing", "manufacturing")
    return _FILE_STAGES.get(name, _DIRECTORY_STAGES.get(folder, ("design",)))


def _copper_nets(change: dict) -> set[str]:
    """在排序后的新旧铜图元中消去共同项，保留重复图元的数量差。

    Args:
        change: 快照中一类走线、过孔或铜区的前后值。

    Returns:
        实际发生变化的网络名集合。
    """

    def counts(items: list[dict] | None) -> Counter[tuple[str, str]]:
        """按网络和完整图元统计重复次数。

        Args:
            items: 某一版本的同类铜图元。

        Returns:
            带网络标识的图元计数。
        """
        return Counter(
            (item.get("net") or item.get("netName") or "", json.dumps(item, sort_keys=True))
            for item in items or []
        )

    old, new = counts(change["before"]), counts(change["after"])
    return {
        net for net, item in old.keys() | new.keys() if net and old[net, item] != new[net, item]
    }


def replacements(diff: dict) -> dict[str, dict]:
    """提取改版前后均有明确料号且确实换型的同位号器件。

    Args:
        diff: 已核对快照与当前原生设计的差异。

    Returns:
        位号与新旧器件属性，排除新增、删除和单纯的显示值变化。
    """
    changes = {}
    for path, change in diff.items():
        if not path.startswith("schematic.components."):
            continue
        old, new = change["before"] or {}, change["after"] or {}
        if any(old.get(k) and new.get(k) and old[k] != new[k] for k in ("mpn", "lcsc")):
            changes[path.removeprefix("schematic.components.")] = change
    return changes


def _native_links(
    project: Path, diff: dict, before: dict, after: dict, reasons: dict[str, set[str]]
) -> dict:
    """用两个版本的端点和当前契约定位受影响的实物与跨端接口。

    Args:
        project: 产品目录。
        diff: 已核对快照来源的逐项变更。
        before: 快照原生回读。
        after: 当前原生回读。
        reasons: 按阶段累积的证据和复查原因。

    Returns:
        位号、网络、端点、机械锚点与采购编码，均来自可回读的资料。
    """
    refs: set[str] = set()
    nets: set[str] = set()
    pins: set[str] = set()
    moved: set[str] = set()
    replaced: set[str] = set()
    for path, change in diff.items():
        section, _, field = path.partition(".")
        kind, _, item = field.partition(".")
        if section == "files":
            continue
        if section == "schematic":
            reasons["schematic"].add(path)
            if kind in ("components", "functions", "nets"):
                for stage in (
                    "electrical",
                    "pinmux",
                    "pcb",
                    "firmware",
                    "simulation",
                    "manufacturing",
                ):
                    reasons[stage].add(path)
            if kind == "components":
                reasons["sourcing"].add(path)
                if item:
                    replaced.add(item)
                else:
                    for parts in change.values():
                        replaced.update(parts or {})
            elif kind == "nets" and item:
                nets.add(item)
            elif kind == "functions" and item:
                pins.add(item)
        elif section == "board":
            reasons["pcb"].add(path)
            reasons["manufacturing"].add(path)
            if kind in ("mechanical", "copper_layers"):
                reasons["contracts"].add(path)
                reasons["enclosure"].add(path)
            elif kind == "footprints" and item:
                moved.add(item)
                old, new = change["before"] or {}, change["after"] or {}
                if old.get("footprint") != new.get("footprint"):
                    reasons["sourcing"].add(path)
                    reasons["schematic"].add(path)
            elif kind in ("pads", "pad_centers_mm") and item:
                pins.add(item)
                if kind == "pads":
                    reasons["schematic"].add(path)
                    nets.update(net for net in change.values() if net)
            elif kind in ("vias", "tracks", "zones"):
                nets.update(_copper_nets(change))
    refs.update(moved | replaced)
    for design in (before, after):
        sheet = design["schematic"] or {}
        for net, members in sheet.get("nets", {}).items():
            if net in nets:
                pins.update(members)
            pins.update(pin for pin in members if pin.partition(".")[0] in refs)
    refs.update(pin.partition(".")[0] for pin in pins)
    for design in (before, after):
        for net, members in (design["schematic"] or {}).get("nets", {}).items():
            if pins.intersection(members):
                nets.add(net)
    contracts = project / "contracts"
    anchors: set[str] = set()
    mechanical = contracts / "mechanical.json"
    if mechanical.is_file():
        anchors = refs.intersection(Mechanical.model_validate_json(mechanical.read_bytes()).anchors)
    for ref in sorted(anchors & (moved | replaced)):
        reason = f"{ref} 对应机械契约锚点，复核开口位置、朝向和净空。"
        reasons["contracts"].add(reason)
        reasons["enclosure"].add(reason)
    pinmap = contracts / "pinmap.json"
    assignments = []
    if pinmap.is_file():
        for pin in PinMap.model_validate_json(pinmap.read_bytes()).pins:
            ref = pin.pin.partition(".")[0]
            if pin.pin in pins or pin.net in nets or ref in replaced:
                assignments.append(pin.model_dump(exclude_none=True))
                if ref in replaced and pin.gpio is not None:
                    reasons["firmware"].add(
                        f"{pin.pin} 的 GPIO{pin.gpio} 连接 {pin.net}，核对复用和启动电平。"
                    )
                    reasons["enclosure"].add(f"{ref} 的控制器型号或封装变化，核对结构净空。")
    offers = {}
    catalog = project / "sourcing.json"
    if catalog.is_file():
        for code, offer in Catalog.model_validate_json(catalog.read_bytes()).offers.items():
            if matched := refs.intersection(offer.refs):
                offers[code] = sorted(matched)
    return {
        "refs": sorted(refs),
        "pins": sorted(pins),
        "nets": sorted(nets),
        "pinmap": assignments,
        "anchors": sorted(anchors),
        "offers": offers,
        "replacements": sorted(replacements(diff)),
    }


def change_impact(
    project: Path,
    product: Product,
    task: Task | None,
    changes: dict | None,
    snapshot: str | None = None,
    only: list[str] | None = None,
) -> dict[str, Any]:
    """合并两类相互独立的基线，按启用模块生成可执行复查清单。

    Args:
        project: 产品根目录。
        product: 当前产品与启用模块。
        task: 用于文件比较的任务，允许仅指定原生快照。
        changes: 相对于任务交接的文件增删改，无基线时为空值。
        snapshot: 可选的原生快照编号，省略时仅依据路径推断。
        only: 本次复查的模块，省略时沿用产品范围。

    Returns:
        复查阶段、原始依据、文件与命令，以及缺少基线或原生资料的说明。
    """
    reasons: dict[str, set[str]] = defaultdict(set)
    files = {name for group in (changes or {}).values() for name in group}
    missing = []
    limits = []
    details = {}
    snapshot_files: dict[str, str] = {}
    links = {}
    if task and changes is None:
        missing.append(f"任务 {task.id} 缺少交接基线。")
    if snapshot is not None:
        diff, before, after = snapshot_diff(project, snapshot)
        snapshot_files = before["files"]
        if not after["schematic"] and not after["board"]:
            missing.append("当前工程缺少可回读的网表和板图。")
        details = {key: values for key, values in diff.items() if not key.startswith("files.")}
        files.update(key.removeprefix("files.") for key in diff if key.startswith("files."))
        if details:
            links = _native_links(project, diff, before, after, reasons)
        for section, label in (("schematic", "原理图网表"), ("board", "PCB")):
            if before[section] and not after[section]:
                missing.append(f"当前工程缺少快照中的{label}。")
            elif not after[section]:
                limits.append(f"缺少{label}，仅追溯可回读的部分。")
    elif changes is None and not task:
        missing.append("请提供已交接的 --task 或改版前的 --snapshot。")
    if any(name.startswith("hardware/") for name in files) and not details:
        limits.append(
            "原生文件摘要已变化，请核对图形、文字和工程设置。可用改版前的快照追溯位号与网络。"
        )
    for name in sorted(files):
        if (
            name.startswith("hardware/")
            and details
            and (not task or task.baseline.get(name) == snapshot_files.get(name))
        ):
            continue
        for stage in _file_stages(name, task):
            reasons[stage].add(name)
    if "sourcing" in reasons and (project / "production/manifest.json").is_file():
        reasons["manufacturing"].add("采购或成本依据已变化，复算已有制造包。")
    selected = active_modules(product, only)
    reviews = {}
    deferred = {}
    for stage, evidence in sorted(reasons.items()):
        if not stage_allowed(stage, product.modules, selected):
            if stage_allowed(stage, product.modules, product.modules):
                deferred[stage] = sorted(evidence)
            continue
        targets = [f"contracts/{name}" for name in stage_contracts(stage, product.eda)]
        command = ["fabloom", "stage-check", str(project), "--stage", stage]
        if task:
            command.extend(["--task", task.id])
        if only:
            command.extend(["--only", ",".join(selected)])
        reviews[stage] = {
            "reasons": sorted(evidence),
            "files": targets + list(STAGES[stage].evidence),
            "command": command,
        }
    return {
        "status": "missing" if missing else "manual_review" if files or details else "pass",
        "snapshot": snapshot,
        "files": sorted(files),
        "native_changes": sorted(details),
        "links": links,
        "reviews": reviews,
        "active_modules": selected,
        "deferred": deferred,
        "missing": missing,
        "limitations": limits,
    }
