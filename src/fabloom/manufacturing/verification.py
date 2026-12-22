"""按工程输入和实际交付文件复验制造包，区分自动判定与工艺复核。"""

import json
import tempfile
from pathlib import Path
from typing import Any

from ..core import digest
from ..project import fingerprints, inspect_design, product_at, sources
from ..project.registry import datasheet_inputs
from ..sourcing import Catalog, release_cost
from ..verification.native import easyeda_report
from .easyeda import check_easyeda_files
from .kicad import assembly_files, check_layers, fabrication_layers
from .stencil import check_stencil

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
        design: 本轮制造或验收已核验的原生设计，独立调用时重新读取。

    Returns:
        文件、报价、装配和钢网差异。
    """
    required = [package / name for name in (*DELIVERABLES, "manifest.json")]
    sheet, board = sources(project)
    required.extend([sheet, project / "sourcing.json"])
    is_easyeda = product_at(project).eda == "easyeda"
    if not is_easyeda:
        required.append(board)
    missing = [str(file) for file in required if not file.is_file()]
    if missing:
        return {"status": "missing", "data_status": "missing", "missing": missing}
    manifest = json.loads((package / "manifest.json").read_bytes())
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        return {"status": "fail", "data_status": "fail", "issues": ["制造包清单结构错误。"]}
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
    archive = package / "gerber.zip"
    data = Catalog.model_validate_json((project / "sourcing.json").read_bytes())
    if design is None:
        design = inspect_design(project)
    if design["files"] != inputs["hardware"] or design["product"] != sheet.stem:
        issues.append("原生回读与当前工程版本不一致。")
        return {"status": "fail", "data_status": "fail", "issues": issues, "missing": missing}
    if not design["board"] or not design["schematic"]:
        state = "fail" if issues else "missing"
        missing.append("嘉立创 PCB、网表或连接清单" if is_easyeda else "KiCad 原理图或 PCB")
        return {"status": state, "data_status": state, "issues": issues, "missing": missing}
    if is_easyeda:
        count, problems = check_easyeda_files(package, design, set(data.excluded))
        issues.extend(problems)
        for kind in ("erc", "drc"):
            report = easyeda_report(project, kind)
            if report["status"] == "missing":
                missing.append(f"嘉立创 {kind.upper()} 记录缺失或已过期")
            elif report["status"] != "pass":
                issues.append(f"嘉立创 {kind.upper()} 未通过")
        manual.append("在嘉立创下单预览中核对器件匹配、贴装方向和适用的热焊盘塞孔工艺。")
    else:
        issues.extend(check_layers(archive, board.stem, fabrication_layers(design["board"])))
        # 从当前 PCB 重新导出，避免仅依赖清单指纹。
        with tempfile.TemporaryDirectory() as tmp:
            expected = Path(tmp)
            count = assembly_files(board, expected, data)
            for name in ("bom.csv", "cpl.csv"):
                if digest(package / name) != digest(expected / name):
                    issues.append(f"{name} 与原生坐标或采购位号不符")
    stencil = check_stencil(project, archive)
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
        expected_cost = release_cost(project, data, design["schematic"], quantity)
    if expected_cost is None or cost != expected_cost:
        issues.append("批量或成本明细与当前报价不符。")
    summary = {}
    if expected_cost is not None:
        # 仅展示从当前工程复算的费用，防止沿用旧包中已经过期的预算结论。
        if "self_assembly" in expected_cost:
            summary = {key: value for key, value in expected_cost.items() if key != "lines"}
        issues.extend(expected_cost["issues"])
        for item in expected_cost["missing"]:
            if item in expected_cost.get("mapping_errors", []):
                missing.append(item)
            else:
                manual.append(item)
    if inputs != release_inputs(project):
        issues.append("复验期间工程输入发生变化。")

    data_status = "fail" if issues else "missing" if missing else "pass"
    needs_review = is_easyeda or summary.get("status") == "missing"
    return {
        "status": "manual_review" if data_status == "pass" and needs_review else data_status,
        "data_status": data_status,
        "assembly_count": count,
        **({"cost": summary} if summary else {}),
        "stencil": stencil,
        "issues": issues,
        "missing": missing,
        "manual_review": list(dict.fromkeys(manual)),
    }
