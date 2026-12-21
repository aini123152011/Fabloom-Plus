"""管理独立产品目录、设计上下文、单写入者锁和原生快照。"""

import json
import shutil
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import Field

from .adapters import easyeda
from .adapters.backend import eda_inspect, eda_sources
from .adapters.kicad import INSTALL, run
from .adapters.kicad.read import board_data, native_check, schematic_data
from .core import StrictModel, digest
from .modules import read_drawing


class Product(StrictModel):
    """产品工程的稳定标识及启用范围。

    Attributes:
        name: 原生文件的共同名称，支持中文。
        version: 当前产品版本。
        eda: 原生编辑器标识。
        modules: 已启用的工程模块。
        pending: 下次会话需要继续处理的事项。
    """

    name: str = Field(pattern=r"^[\w-]+$")
    version: str = Field(default="0.1.0", min_length=1)
    eda: Literal["kicad", "easyeda"] = "kicad"
    modules: list[Literal["hardware", "simulation", "firmware", "enclosure", "software"]] = [
        "hardware"
    ]
    pending: list[str] = []


def write_json(path: Path, data: dict) -> None:
    """独占创建可追踪的 UTF-8 JSON 文件。

    Args:
        path: 待写文件，父目录必须存在。
        data: 可序列化的数据。

    Raises:
        FileExistsError: 同名文件已经存在。
    """
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text + "\n")


def publish_directory(stage: Path, destination: Path) -> None:
    """在同一文件系统内发布暂存目录，短暂等待 Windows 释放文件句柄。

    Args:
        stage: 当前写入者生成并已验证的目录。
        destination: 发布目标，必须尚未被占用。

    Raises:
        FileExistsError: 发布期间其他写入者已经创建了目标。
        OSError: 目录无法重命名或 Windows 文件占用持续存在。
    """
    for delay in (0, 0.05, 0.1, 0.2, 0.4):
        if delay:
            time.sleep(delay)
        if destination.exists():
            raise FileExistsError(f"发布目标已存在 {destination}")
        try:
            stage.rename(destination)
            return
        except PermissionError as exc:
            # Windows 在关闭新文件后仍可能短时拒绝移动其父目录。
            if getattr(exc, "winerror", None) not in (5, 32, 33) or delay == 0.4:
                raise


def initialize(
    root: Path,
    name: str | None = None,
    full: bool = False,
    eda: Literal["kicad", "easyeda"] = "kicad",
) -> dict:
    """创建产品工程，--eda 选择编辑器，--full 启用全部模块。

    Args:
        root: 新产品目录，可以是已有的空目录。
        name: 原生工程名称，默认取目录名。
        full: 同时开启仿真、固件、外壳和配套软件模块。
        eda: 编辑器类型，默认 kicad，嘉立创 EDA 专业版使用 easyeda。

    Returns:
        工程位置和产品配置。

    Raises:
        ValueError: 目录已有内容或名称无效。
    """
    root = root.resolve()
    product = Product(name=name or root.name, eda=eda)
    if full:
        product.modules.extend(["simulation", "firmware", "enclosure", "software"])
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ValueError(f"请为新工程指定空目录 {root}")
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp) / "product"
        stage.mkdir()
        for directory in [*product.modules, "contracts", "audit", "datasheets"]:
            (stage / directory).mkdir()
        write_json(stage / "product.json", product.model_dump())
        for filename, text in {
            "spec.md": f"# {product.name} 产品规格\n\n## 供电和负载\n\n## 接口和尺寸\n\n## 验收条件\n",
            "decisions.md": "# 设计决策与依据\n",
            "AGENTS.md": "# 产品工程规范\n\n先读规格、决策、契约和原生工程。修改前保存快照，同一 EDA 文档只允许一个写入者。保存后重读网表，运行 ERC、适用的 DRC 和视觉复核，记录遗留事项。\n",
        }.items():
            (stage / filename).write_text(text, encoding="utf-8")
        if full:
            write_json(stage / "contracts/pinmap.json", {"pins": []})
            write_json(
                stage / "contracts/mechanical.json",
                {"width_mm": None, "height_mm": None, "holes": []},
            )
            (stage / "contracts/protocol.md").write_text("# 通信协议\n", encoding="utf-8")
        if root.is_dir():
            root.rmdir()
        publish_directory(stage, root)
    return {"project": str(root), **product.model_dump()}


def product_at(root: Path) -> Product:
    """读取产品配置并检查工程标识。

    Args:
        root: 产品根目录。

    Returns:
        通过模式验证的产品元数据。

    Raises:
        ValueError: 配置无效或缺少硬件模块。
    """
    product = Product.model_validate_json((root / "product.json").read_bytes())
    if "hardware" not in product.modules:
        raise ValueError("当前版本需要启用 hardware 模块。")
    return product


def sources(root: Path) -> tuple[Path, Path]:
    """定位同名原理图与电路板。

    Args:
        root: 产品根目录。

    Returns:
        原理图和 PCB 的绝对路径，允许尚未创建。
    """
    product = product_at(root)
    return eda_sources(root, product.name, product.eda)


def get_project_context(project: Path) -> dict[str, Any]:
    """读取当前产品的规格、决策、待办、契约和磁盘文件指纹。

    Args:
        project: 含 product.json 的产品根目录。

    Returns:
        产品上下文和原生文件摘要，契约按文件名索引。
    """
    product = product_at(project)
    contracts = {}
    for name in (
        "pinmap.json",
        "mechanical.json",
        "protocol.md",
        "constraints.json",
        "easyeda.json",
    ):
        path = project / "contracts" / name
        if path.is_file():
            text = path.read_text(encoding="utf-8-sig")
            contracts[name] = json.loads(text) if name.endswith("json") else text
    return {
        "product": product.model_dump(),
        "spec": (project / "spec.md").read_text(encoding="utf-8-sig"),
        "decisions": (project / "decisions.md").read_text(encoding="utf-8-sig"),
        "contracts": contracts,
        "files": fingerprints(project),
    }


def fingerprints(root: Path) -> dict[str, str]:
    """计算硬件目录中原生文件和项目库的内容摘要。

    Args:
        root: 产品根目录。

    Returns:
        相对文件路径到哈希值的映射，排除界面状态及备份。
    """
    return {
        p.relative_to(root).as_posix(): digest(p)
        for p in sorted((root / "hardware").rglob("*"))
        if p.is_file()
        and p.suffix
        in {
            ".kicad_pro",
            ".kicad_sch",
            ".kicad_pcb",
            ".kicad_sym",
            ".kicad_mod",
            ".kicad_dru",
            ".eprj3",
            ".esch2",
            ".epcb2",
            ".ecfg",
            ".evar",
            ".epan2",
            ".enet",
            ".epro2",
        }
    }


@contextmanager
def writer(root: Path) -> Iterator[None]:
    """在一次受控写入期间独占工程，尊重 KiCad 编辑器锁。

    Args:
        root: 产品根目录。

    Yields:
        可进行写入的独占时间段。

    Raises:
        ValueError: 当前工程已有写入者。
    """
    lock = root / ".fabloom.lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as exc:
        raise ValueError(f"工程已有写入锁 {lock}") from exc
    try:
        if any((root / "hardware").glob("*.lck")):
            raise ValueError("KiCad 正在编辑该工程，请先保存并关闭文档。")
        yield
    finally:
        lock.unlink(missing_ok=True)


def generate(root: Path, plan: Path, source: Path | None = None, sync_board: bool = False) -> dict:
    """对照计划验收官方编辑器保存的单页工程，核验通过后发布到空硬件目录。

    Args:
        root: 已初始化的产品目录。
        plan: 绘图计划 JSON 文件。
        source: 在官方编辑器保存的工程目录，嘉立创默认使用产品硬件目录。
        sync_board: 同时验收在 KiCad 中从原理图更新的 PCB。

    Returns:
        版本、原生 ERC、实际连接和已发布文件的摘要，或缺失输入的提示。

    Raises:
        ValueError: 目录非空、工具版本不符、原生检查或网表核对失败。
    """
    root = root.resolve()
    product = product_at(root)
    if product.eda == "easyeda":
        sheet, archive = sources(root)
        if source:
            sheet = source / sheet.name
            archive = source / archive.name
        native = sheet.parent if any(sheet.parent.rglob("*.esch2")) else None
        if native is None and archive.is_file():
            native = archive
        return easyeda.easyeda_check(plan, sheet if sheet.is_file() else None, native)
    drawing = read_drawing(plan)
    hardware = root / "hardware"
    if source is None:
        return {
            "status": "missing",
            "reason": f"请在 KiCad 10 中按计划绘制并另存 {product.name}.kicad_pro，使用 --source 指定工程目录。",
            "install": INSTALL,
        }
    version = run("version")
    if not version.startswith("10."):
        raise ValueError(f"检测到 KiCad {version}。{INSTALL}")
    with writer(root), tempfile.TemporaryDirectory(dir=root) as tmp:
        if hardware.exists() and any(hardware.iterdir()):
            raise ValueError("硬件目录已有设计，请先保存快照并在独立工程生成候选版本。")
        stage = Path(tmp) / "hardware"
        stage.mkdir()
        sheet = stage / f"{product.name}.kicad_sch"
        suffixes = [".kicad_pro", ".kicad_sch"]
        if sync_board:
            suffixes.append(".kicad_pcb")
        originals = [source / (product.name + suffix) for suffix in suffixes]
        for path in originals:
            if not path.is_file():
                raise ValueError(f"请先在 KiCad 10 中保存 {path.name}，核对 --source 路径。")
        baseline = {path: digest(path) for path in originals}
        for path in originals:
            shutil.copyfile(path, stage / path.name)
        if any(digest(stage / p.name) != key or digest(p) != key for p, key in baseline.items()):
            raise ValueError("复制期间原生工程发生变化，请保存后重试。")
        erc = native_check(sheet)
        if erc["status"] != "pass":
            raise ValueError(f"原生 ERC 失败 {erc['issues']}")
        actual = schematic_data(sheet)
        expected = {name: sorted(pins) for name, pins in drawing.nets.items()}
        # KiCad 按引脚名自动生成未连接网络，名称可能随官方库版本变化。
        floating = {
            net: pins
            for net, pins in actual["nets"].items()
            if net.startswith("unconnected-(") and len(pins) == 1
        }
        if sorted(pins[0] for pins in floating.values()) != sorted(drawing.no_connect):
            raise ValueError(f"未连接引脚与计划不一致 {floating}")
        expected.update(floating)
        parts = {
            p.reference: {
                **p.model_dump(include={"value", "footprint", "symbol"}),
                **{k.lower(): v for k, v in p.properties.items()},
            }
            for p in drawing.parts
            if not p.reference.startswith("#")
        }
        if actual["nets"] != expected or actual["components"] != parts:
            raise ValueError(f"原生回读与计划不一致，实际结果 {actual}")
        if sync_board:
            board = board_data(sheet.with_suffix(".kicad_pcb"))
            if board["pads"] != {pin: net for net, pins in expected.items() for pin in pins}:
                raise ValueError(f"同步后的焊盘与原理图不一致 {board['pads']}")
        # 仅发布通过核验的原生文件，检查期间生成的临时文件留在暂存目录。
        release = Path(tmp) / "verified"
        release.mkdir()
        for suffix in suffixes:
            verified = sheet.with_suffix(suffix)
            verified.rename(release / verified.name)
        # Windows 无法用目录重命名覆盖空目录。rmdir 同时阻止覆盖并发新增的内容。
        if hardware.is_dir():
            hardware.rmdir()
        publish_directory(release, hardware)
    return {
        "status": "pass",
        "kicad": version,
        "source": str(source.resolve()),
        "erc": erc,
        "schematic": actual,
        "files": fingerprints(root),
        "board": "verified_pads" if sync_board else "missing",
    }


def inspect_design(project: Path, include_fills: bool = False) -> dict[str, Any]:
    """从磁盘重新采集原生设计，检测读取期间的并发修改。

    Args:
        project: 产品根目录。
        include_fills: 是否回读逐层填充多边形，默认关闭。

    Returns:
        实际器件、网表、封装和几何信息，缺失的设计以空值表示。

    Raises:
        ValueError: 采集过程中原生文件发生变化。
    """
    product = product_at(project)
    before = fingerprints(project)
    schematic, pcb = eda_inspect(project, product.name, product.eda, include_fills)
    data = {"product": product.name, "files": before, "schematic": schematic, "board": pcb}
    if before != fingerprints(project):
        raise ValueError("采集时原生工程发生变化，请保存后重新读取。")
    return data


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
                target.write_bytes((project / rel).read_bytes())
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
    if not snapshot_id or not snapshot_id.replace("-", "").isalnum():
        raise ValueError("快照标识无效。")
    folder = project / "audit/snapshots" / snapshot_id
    before = json.loads((folder / "design.json").read_bytes())
    after = inspect_design(project)
    if before["product"] != after["product"] or fingerprints(folder) != before["files"]:
        raise ValueError("快照和当前工程不匹配或原生证据已被改动。")
    # 旧版快照缺少引脚功能和铜区边界。只从已核对指纹的快照副本补读。
    sheet, board = sources(project)
    if (
        product_at(project).eda == "kicad"
        and before["schematic"]
        and "functions" not in before["schematic"]
    ):
        before["schematic"] = schematic_data(folder / "hardware" / sheet.name)
    if (
        product_at(project).eda == "kicad"
        and before["board"]
        and (
            "copper_layers" not in before["board"]
            or "pad_centers_mm" not in before["board"]
            or any("outlines" not in zone for zone in before["board"].get("zones", []))
        )
    ):
        before["board"] = board_data(folder / "hardware" / board.name)
    changes = {}
    for section in ("files", "schematic", "board"):
        old, new = before[section] or {}, after[section] or {}
        for key in sorted(old.keys() | new.keys()):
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
    return {"snapshot": snapshot_id, "changes": changes}
