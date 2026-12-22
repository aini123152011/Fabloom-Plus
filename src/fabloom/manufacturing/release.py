"""导出或接收原生制造资料，核验后发布候选目录。"""

import shutil
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from ..adapters.kicad import run
from ..core import digest
from ..core.storage import publish_directory, write_json, writer
from ..project import product_at, sources
from ..sourcing import Catalog, release_cost
from ..verification.native import erc
from ..verification.review import review_design
from .kicad import assembly_files, fabrication_layers
from .verification import DELIVERABLES, release_inputs, verify_package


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
    _, board = sources(project)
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
            erc(project)["status"] != "pass"
            or checks["layout"]["status"] in ("fail", "missing")
            or checks["connectivity"]["status"] != "pass"
        ):
            raise ValueError("请先修正原生电气、布线或网表问题。")
        contracts = checks["contracts"]
        if contracts["status"] in ("fail", "missing"):
            raise ValueError(f"契约未通过 {contracts}")
        data = Catalog.model_validate_json(quotation.read_bytes())
        cost = release_cost(project, data, design["schematic"], quantity)
        if cost["status"] == "fail" or cost.get("mapping_errors"):
            raise ValueError(f"清单核验失败 {cost.get('issues')} {cost.get('missing')}")
        stage = Path(tmp) / "release"
        stage.mkdir()
        if easyeda_export is not None:
            if not design["board"]:
                raise ValueError("请先在嘉立创保存 PCB 并导出原生网表。")
            # 保留官方导出的原始表格及钻孔文件，复验时按文件实际编码解析。
            for name in DELIVERABLES:
                shutil.copyfile(easyeda_export / name, stage / name)
            count = len(design["board"]["footprints"].keys() - data.excluded.keys())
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
                ",".join(fabrication_layers(design["board"])),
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
                "--excellon-separate-th",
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
        verified = verify_package(project, stage, design)
        if verified["status"] not in {"pass", "manual_review"} or before != release_inputs(project):
            raise ValueError(f"制造包复验失败或输入已变化 {verified}")
        publish_directory(stage, output)
    return {
        "status": "manual_review",
        "output": str(output),
        "assembly_count": count,
        "missing": cost["missing"],
        **({"cost": verified["cost"]} if "cost" in verified else {}),
        "manual_review": [
            note for note in verified["manual_review"] if note not in cost["missing"]
        ],
        "stencil": verified["stencil"],
    }
