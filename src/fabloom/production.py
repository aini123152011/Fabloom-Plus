"""以已回读的原生工程为依据生成制造候选包。"""

import csv
import io
import json
import math
import shutil
import tempfile
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from .adapters.kicad import run
from .adapters.kicad.read import board_data, native_check
from .checks import datasheet_inputs, easyeda_report, review_design
from .core import digest
from .project import (
    fingerprints,
    inspect_design,
    product_at,
    publish_directory,
    sources,
    write_json,
    writer,
)
from .sourcing import Catalog, estimate_cost, price_batch
from .stencil import check_stencil

LAYERS = (
    "F.Cu",
    "B.Cu",
    "F.Mask",
    "B.Mask",
    "F.Paste",
    "B.Paste",
    "F.Silkscreen",
    "B.Silkscreen",
    "Edge.Cuts",
)
DELIVERABLES = ("gerber.zip", "bom.csv", "cpl.csv")


def release_inputs(project: Path) -> dict[str, Any]:
    """记录生成装配和制造文件所依赖的输入。

    Args:
        project: 产品根目录。

    Returns:
        原生工程、报价和契约的 SHA-256 指纹。
    """
    return {
        "hardware": fingerprints(project),
        "sourcing_sha256": digest(project / "sourcing.json"),
        "contracts": datasheet_inputs(project)
        | {
            file.relative_to(project).as_posix(): digest(file)
            for file in sorted((project / "contracts").rglob("*"))
            if file.is_file()
        },
    }


def assembly_files(board: Path, stage: Path, data: Catalog) -> int:
    """对照采购位号裁剪装配坐标，保留 KiCad 的角度与坐标原点。

    Args:
        board: 已检查的 PCB。
        stage: 临时导出目录。
        data: 经过位号、厂商和型号比对的采购表。

    Returns:
        需要贴装的器件数量。

    Raises:
        ValueError: 坐标缺件、重复、含未知器件或层名无效。
    """
    path = stage / "positions.csv"
    run(
        "pcb",
        "export",
        "pos",
        "--format",
        "csv",
        "--units",
        "mm",
        "--exclude-dnp",
        "-o",
        path,
        board,
    )
    rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))
    placements = {r["Ref"]: r for r in rows}
    wanted = {ref for offer in data.offers.values() for ref in offer.refs}
    if not wanted or len(placements) != len(rows) or set(placements) - set(data.excluded) != wanted:
        raise ValueError("原生贴片坐标与待采购位号不一致。")
    with (stage / "bom.csv").open("w", encoding="utf-8-sig", newline="") as output:
        table = csv.writer(output)
        table.writerow(["Comment", "Designator", "Footprint", "LCSC Part #", "Manufacturer"])
        for code, offer in data.offers.items():
            if not offer.refs:
                continue
            packages = {placements[ref]["Package"] for ref in offer.refs}
            if len(packages) != 1:
                raise ValueError(f"{code} 使用多个不同封装。")
            table.writerow(
                [offer.mpn, ",".join(offer.refs), packages.pop(), code, offer.manufacturer]
            )
    with (stage / "cpl.csv").open("w", encoding="utf-8-sig", newline="") as output:
        table = csv.writer(output)
        table.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for ref in sorted(wanted):
            row = placements[ref]
            side = row["Side"].lower()
            if side not in ("top", "bottom"):
                raise ValueError(f"{ref} 层名无效。")
            table.writerow(
                [ref, row["PosX"] + "mm", row["PosY"] + "mm", side.capitalize(), row["Rot"]]
            )
    path.unlink()
    return len(wanted)


def fabrication_layers(board: Path) -> tuple[str, ...]:
    """根据启用的原生铜层确定制造层，避免漏导内层。

    Args:
        board: 已保存的 PCB 文件。

    Returns:
        铜层、阻焊、焊膏、丝印和外形的原生层名称。

    Raises:
        ValueError: 铜层堆叠缺失或超出当前支持的范围。
    """
    copper = board_data(board)["copper_layers"]
    if copper not in (["F.Cu", "B.Cu"], ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]):
        raise ValueError(f"目前仅支持双层和四层 PCB，实际铜层为 {copper}。")
    return (*copper, *LAYERS[2:])


def check_layers(archive: Path, name: str, layers: tuple[str, ...] = LAYERS) -> list[str]:
    """核对双层或四层板 Gerber 和 Excellon 文件的完整性。

    Args:
        archive: 制造文件压缩包。
        name: 原生 PCB 文件的基本名称。
        layers: 由实际设计读取的制造层，默认双层。

    Returns:
        缺层、文件损坏或重复项的说明。
    """
    expected = {f"{name}-{layer.replace('.', '_')}.gbr" for layer in layers}
    issues = []
    try:
        with ZipFile(archive) as files:
            names = files.namelist()
            if len(names) != len(set(names)) or files.testzip() is not None:
                issues.append("压缩包内有重名文件或校验失败。")
            gerbers = {item for item in names if item.lower().endswith(".gbr")}
            if gerbers != expected:
                issues.append(f"制造层清单差异 {sorted(gerbers ^ expected)}")
            for item in sorted(gerbers):
                content = files.read(item).strip()
                if b"%FS" not in content or not content.endswith(b"M02*"):
                    issues.append(f"Gerber 格式或结束标记异常 {item}")
            drills = [item for item in names if item.lower().endswith(".drl")]
            if not drills:
                issues.append("缺少 Excellon 钻孔文件。")
            for item in drills:
                content = files.read(item).strip()
                if not content.startswith(b"M48") or not content.endswith(b"M30"):
                    issues.append(f"钻孔文件不完整 {item}")
    except BadZipFile:
        issues.append("制造压缩包损坏。")
    return issues


def _easyeda_table(path: Path) -> list[dict[str, str]]:
    """读取嘉立创专业版的 UTF-16 制表符表格或转存后的 UTF-8 CSV。

    Args:
        path: 官方物料或坐标文件路径。

    Returns:
        以原始英文字段名索引的表格行。
    """
    raw = path.read_bytes()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    text = raw.decode(encoding)
    delimiter = "\t" if "\t" in text.partition("\n")[0] else ","
    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter, strict=True))


def _easyeda_layers(archive: Path, copper_count: int) -> list[str]:
    """按原生铜层数复核嘉立创默认命名的制板层和钻孔文件。

    Args:
        archive: 嘉立创原始 Gerber 压缩包。
        copper_count: 原生工程启用的铜层总数，包含顶层和底层。

    Returns:
        缺失层、重复层或格式异常的说明。
    """
    if copper_count < 2:
        return ["嘉立创原生外层铜信息不完整。"]
    expected = {".GTL", ".GBL", ".GTS", ".GBS", ".GKO"}
    expected.update(f".G{n}" for n in range(1, copper_count - 1))
    issues = []
    try:
        with ZipFile(archive) as files:
            names = files.namelist()
            if len(names) != len(set(names)) or files.testzip() is not None:
                return ["嘉立创制造包重名或校验失败。"]
            extensions = [Path(name).suffix.upper() for name in names]
            if ".DRL" not in extensions:
                issues.append("缺少嘉立创钻孔文件。")
            for ext in sorted(expected):
                if extensions.count(ext) != 1:
                    issues.append(f"嘉立创制板层缺失或重复 {ext}")
            for name, ext in zip(names, extensions, strict=True):
                if ext.startswith(".G") and ext[2:].isdigit() and ext not in expected:
                    issues.append(f"嘉立创存在多余内层 {ext}")
                if ext == ".DRL":
                    data = files.read(name).strip()
                    if b"M48" not in data.splitlines() or not data.endswith(b"M30"):
                        issues.append(f"钻孔文件不完整 {name}")
                elif ext in expected | {".GTO", ".GBO", ".GTP", ".GBP"}:
                    data = files.read(name).strip()
                    if b"%FS" not in data or not data.endswith(b"M02*"):
                        issues.append(f"Gerber 文件不完整 {name}")
    except BadZipFile:
        issues.append("嘉立创制造压缩包损坏。")
    return issues


def check_easyeda_files(package: Path, design: dict) -> tuple[int, list[str]]:
    """按专业版网表和原生 PCB 逐件核对物料及贴装原点。

    Args:
        package: 含 gerber.zip、bom.csv 与 cpl.csv 的目录。
        design: 同一版本的专业版原理图和 PCB 回读结果。

    Returns:
        唯一位号数及错误列表。坐标按毫米比较，角度按度比较。
    """
    board = design["board"]
    components = design["schematic"]["components"]
    placements = board["footprints"]
    issues = _easyeda_layers(package / "gerber.zip", len(board["copper_layers"]))
    if any(item["verification"]["status"] != "pass" for item in [design["schematic"], board]):
        issues.append("嘉立创原生文档与独立连接清单不一致。")
    bom: dict[str, str] = {}
    seen: set[str] = set()
    try:
        for row in _easyeda_table(package / "bom.csv"):
            refs = [ref.strip() for ref in row["Designator"].split(",")]
            if int(row["Quantity"]) != len(refs):
                issues.append(f"BOM 数量与位号不符 {refs}")
            for ref in refs:
                part = components.get(ref, {})
                if (
                    ref in bom
                    or ref not in placements
                    or (row["Supplier Part"], row["Manufacturer Part"])
                    != (part.get("lcsc"), part.get("mpn"))
                ):
                    issues.append(f"BOM 位号重复或物料不符 {ref}")
                bom[ref] = row["Footprint"]
        for row in _easyeda_table(package / "cpl.csv"):
            ref = row["Designator"]
            if ref in seen or ref not in placements or bom.get(ref) != row["Footprint"]:
                issues.append(f"CPL 位号重复、未知或封装不符 {ref}")
                continue
            seen.add(ref)
            position = placements[ref]
            # 官方坐标表使用画布坐标原点，板框左上角的相对坐标会翻转 Y 轴。
            point = [float(row[key].removesuffix("mm")) for key in ("Mid X", "Mid Y")]
            angle = math.remainder(float(row["Rotation"]) - position["angle"], 360.0)
            if (
                row["Layer"] != {1: "T", 2: "B"}[position["layer"]]
                or not math.isclose(angle, 0, abs_tol=0.001)
                or not math.dist(point, position["origin_mm"]) <= 0.001
            ):
                issues.append(f"CPL 与原生位置、板面或角度不符 {ref}")
    except (KeyError, TypeError, ValueError, AttributeError, csv.Error) as exc:
        issues.append(f"嘉立创物料表或坐标表格式错误 {exc}")
    if not seen or seen != set(placements) or set(bom) != seen:
        issues.append("BOM、CPL 与嘉立创 PCB 位号集合不一致。")
    return len(seen), issues


def verify_release(project: Path, package: Path) -> dict[str, Any]:
    """对照当前工程重新核验制造包、装配坐标、报价和契约。

    Args:
        project: 含原生工程和采购清单的产品根目录。
        package: 含 manifest.json 的制造候选包目录。

    Returns:
        复验状态、装配数量、钢网检查结果、文件差异与待核事项。
    """
    return verify_package(project, package)


def verify_package(project: Path, package: Path, design: dict | None = None) -> dict[str, Any]:
    """复验交付文件，整机验收时复用本次已核对指纹的网表。

    Args:
        project: 产品根目录。
        package: 制造包目录。
        design: 同一次整机复验中的原生设计，独立调用时重新读取。

    Returns:
        文件、报价、装配和钢网差异。
    """
    required = [package / name for name in (*DELIVERABLES, "manifest.json")]
    sheet, board = sources(project)
    required.extend([sheet, project / "sourcing.json"])
    if sheet.suffix != ".enet":
        required.append(board)
    missing = [str(file) for file in required if not file.is_file()]
    if missing:
        return {"status": "missing", "missing": missing}
    manifest = json.loads((package / "manifest.json").read_bytes())
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        return {"status": "fail", "issues": ["制造包清单结构错误。"]}
    inputs = release_inputs(project)
    issues = []
    manual = []
    for key, value in inputs.items():
        if key == "contracts" and key not in manifest:
            missing.append("旧版清单缺少契约指纹，请重新导出。")
        elif manifest.get(key) != value:
            issues.append(f"工程输入与制造包不一致 {key}")
    if set(manifest["files"]) != set(DELIVERABLES):
        issues.append("交付文件清单异常。")
    for name in DELIVERABLES:
        if manifest["files"].get(name) != digest(package / name):
            issues.append(f"文件指纹不一致 {name}")
    is_easyeda = product_at(project).eda == "easyeda"
    archive = package / "gerber.zip"
    data = Catalog.model_validate_json((project / "sourcing.json").read_bytes())
    if is_easyeda:
        design = design or inspect_design(project)
        if not design["board"] or not design["schematic"]:
            return {"status": "missing", "missing": ["嘉立创 PCB、网表或连接清单"]}
        count, problems = check_easyeda_files(package, design)
        issues.extend(problems)
        for kind in ("erc", "drc"):
            report = easyeda_report(project, kind)
            if report["status"] == "missing":
                missing.append(f"嘉立创 {kind.upper()} 记录缺失或已过期")
            elif report["status"] != "pass":
                issues.append(f"嘉立创 {kind.upper()} 未通过")
        stencil = {"status": "manual_review", "reason": "在嘉立创核对钢网、热焊盘塞孔和贴装方向。"}
    else:
        issues.extend(check_layers(archive, board.stem, fabrication_layers(board)))
        stencil = check_stencil(project, archive)
        # 从当前 PCB 重新导出，避免仅依赖清单指纹。
        with tempfile.TemporaryDirectory() as tmp:
            expected = Path(tmp)
            count = assembly_files(board, expected, data)
            for name in ("bom.csv", "cpl.csv"):
                if digest(package / name) != digest(expected / name):
                    issues.append(f"{name} 与原生坐标或采购位号不符")
    if stencil["status"] == "manual_review":
        manual.append(stencil["reason"])
    elif stencil["status"] != "pass":
        issues.extend(stencil.get("issues", [stencil.get("reason", "钢网检查失败。")]))

    if count != manifest.get("assembly_count"):
        issues.append("贴装数量与清单不符。")
    cost = manifest.get("cost")
    quantity = cost.get("quantity") if isinstance(cost, dict) else None
    expected_cost = None
    if type(quantity) is int and quantity > 0:
        if design is None:
            expected_cost = estimate_cost(project, quantity)
        elif design["files"] == fingerprints(project) and design["schematic"]:
            expected_cost = price_batch(data, design["schematic"], quantity, None)
    if expected_cost is None or cost != expected_cost:
        issues.append("批量或成本明细与当前报价不符。")
    else:
        manual.extend(cost["missing"])
        if is_easyeda:
            manual.extend(cost.get("mapping_errors", []))
            manual.extend(cost.get("issues", []))
    if inputs != release_inputs(project):
        issues.append("复验期间工程输入发生变化。")
    status = "manual_review" if is_easyeda else "pass"
    if issues:
        status = "fail"
    elif missing:
        status = "missing"
    return {
        "status": status,
        "assembly_count": count,
        "stencil": stencil,
        "issues": issues,
        "missing": missing,
        "manual_review": list(dict.fromkeys(manual)),
    }


def manufacture(
    project: Path, output: Path, quantity: int = 5, easyeda_export: Path | None = None
) -> dict[str, object]:
    """核验原生设计并生成含采购缺口的独立制造候选目录。

    Args:
        project: 含硬件、契约和采购快照的工程根目录。
        output: 尚未使用的交付目录。
        quantity: 用于物料可得性检查的板数。
        easyeda_export: 嘉立创官方导出的三件套目录，省略时提示用户先导出。

    Returns:
        贴片数量、输出目录和待复核的采购事项。

    Raises:
        ValueError: 原生检查失败、网表或采购位号不符、文件缺失或检查期间设计变化。
    """
    is_easyeda = product_at(project).eda == "easyeda"
    sheet, board = sources(project)
    if is_easyeda and easyeda_export is None:
        return {
            "status": "manual_review",
            "reason": "请在嘉立创 EDA 复核 ERC、DRC、飞线和图面后导出生产资料。",
        }
    if easyeda_export is not None and not is_easyeda:
        raise ValueError("仅嘉立创工程可使用嘉立创导出目录。")
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with writer(project), tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        before = release_inputs(project)
        quotation = project / "sourcing.json"
        design, checks = review_design(project)
        if (
            (easyeda_export is None and native_check(sheet)["status"] != "pass")
            or checks["layout"]["status"] in ("fail", "missing")
            or checks["connectivity"]["status"] != "pass"
        ):
            raise ValueError("请先修正原生电气、布线或网表问题。")
        contracts = checks["contracts"]
        if contracts["status"] in ("fail", "missing"):
            raise ValueError(f"契约未通过 {contracts}")
        data = Catalog.model_validate_json(quotation.read_bytes())
        cost = price_batch(data, design["schematic"], quantity, None)
        if easyeda_export is None and (cost["status"] == "fail" or cost.get("mapping_errors")):
            raise ValueError(f"清单核验失败 {cost.get('issues')} {cost.get('missing')}")
        stage = Path(tmp) / "release"
        stage.mkdir()
        if easyeda_export is not None:
            if not design["board"]:
                raise ValueError("请先在嘉立创保存 PCB 并导出原生网表。")
            # 保留官方导出的原始表格及钻孔文件，复验时按文件实际编码解析。
            for name in DELIVERABLES:
                shutil.copyfile(easyeda_export / name, stage / name)
            count = len(design["board"]["footprints"])
        else:
            factory = Path(tmp) / "fabrication"
            factory.mkdir()
            run(
                "pcb",
                "export",
                "gerbers",
                "--check-zones",
                "--no-protel-ext",
                "-l",
                ",".join(fabrication_layers(board)),
                "-o",
                factory,
                board,
            )
            run(
                "pcb",
                "export",
                "drill",
                "--format",
                "excellon",
                "--drill-origin",
                "absolute",
                "-o",
                factory,
                board,
            )
            with ZipFile(stage / "gerber.zip", "x", compression=ZIP_DEFLATED) as archive:
                for file in sorted(factory.iterdir()):
                    if not file.stat().st_size:
                        raise ValueError(f"空制造文件 {file.name}")
                    archive.write(file, file.name)
            count = assembly_files(board, stage, data)
        write_json(
            stage / "manifest.json",
            {
                **before,
                "files": {p.name: digest(p) for p in stage.iterdir()},
                "assembly_count": count,
                "cost": cost,
                "review": "复核供应商贴片方向、手册、热孔工艺和实物装配。",
            },
        )
        verified = verify_release(project, stage)
        if verified["status"] not in {"pass", "manual_review"} or before != release_inputs(project):
            raise ValueError(f"制造包复验失败或输入已变化 {verified}")
        publish_directory(stage, output)
    return {
        "status": "manual_review",
        "output": str(output),
        "assembly_count": count,
        "missing": cost["missing"],
        "manual_review": [
            note for note in verified["manual_review"] if note not in cost["missing"]
        ],
        "stencil": verified["stencil"],
    }
