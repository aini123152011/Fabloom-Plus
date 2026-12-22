"""对两种编辑器的原生输入做隔离核验，按操作类型发布结果。"""

import json
import tempfile
from pathlib import Path

from ..adapters.easyeda.archive import export_files
from ..adapters.easyeda.backend import EasyEdaBackend
from ..adapters.easyeda.read import check_export
from ..adapters.kicad import INSTALL
from ..adapters.kicad.drawing import check_drawing, drawing_files
from ..core.storage import write_json, writer
from ..project.context import backend_at, fingerprints
from .modules import Assembly, resolve_plan
from .workflow import DesignInputs, publish_hardware, stage_files


def generate(root: Path, plan: Path, source: Path | None = None, sync_board: bool = False) -> dict:
    """核验原生设计，KiCad 发布到空硬件目录，嘉立创返回只读核验结果。

    Args:
        root: 已初始化的产品目录。
        plan: 工作区模块组合、KiCad 绘图计划或嘉立创逐脚验收清单。
        source: 在官方编辑器保存的工程目录，嘉立创默认使用产品硬件目录。
        sync_board: 同时验收在 KiCad 中从原理图更新的 PCB。

    Returns:
        操作类型、原生核验结果和输入位置，或缺失输入的提示。

    Raises:
        ValueError: 发布目录非空、输入变化、工具版本不符或原生核验失败。
    """
    root = root.resolve()
    hardware = root / "hardware"
    inputs = DesignInputs(root / "product.json", plan)
    backend = backend_at(root)
    name = backend.name
    data = json.loads(plan.read_bytes())
    easyeda = isinstance(backend, EasyEdaBackend)
    resolved = None
    if not easyeda or isinstance(data, dict) and "modules" in data:
        resolved = resolve_plan(data, root)
        if isinstance(resolved, Assembly):
            resolved.require_valid()
    if easyeda:
        source = (source or hardware).resolve()
        paths = export_files(source, name)
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            native = stage_files(source, paths, stage)
            manifest = plan
            if isinstance(resolved, Assembly):
                if resolved.page is None:
                    raise ValueError("请在组合计划的 easyeda 中指定目标工程和原生图页编号。")
                manifest = stage / "easyeda.json"
                write_json(manifest, resolved.page.model_dump(mode="json"))
            report = check_export(manifest, stage, name)
            if export_files(source, name) != paths:
                raise ValueError("核验期间专业版原生文档清单发生变化。")
            native.verify()
            inputs.verify()
            if isinstance(resolved, Assembly):
                resolved.verify(root)
                report["assembly"] = resolved.report
        return {**report, "operation": "verify_only", "source": str(source)}

    if resolved is None:
        raise ValueError("请提供原理图绘图计划。")
    drawing = resolved.drawing if isinstance(resolved, Assembly) else resolved
    if source is None:
        return {
            "status": "missing",
            "reason": f"请在 KiCad 10 中按计划绘制并另存 {name}.kicad_pro，使用 --source 指定工程目录。",
            "install": INSTALL,
        }
    source = source.resolve()
    paths = drawing_files(source, name, sync_board)
    with writer(root), tempfile.TemporaryDirectory(dir=root) as tmp:
        if hardware.exists() and any(hardware.iterdir()):
            raise ValueError("硬件目录已有设计，请先保存快照并在独立工程生成候选版本。")
        stage = Path(tmp) / "hardware"
        native = stage_files(source, paths, stage)
        report = check_drawing(stage / f"{name}.kicad_sch", drawing, sync_board)
        native.verify()
        inputs.verify()
        if isinstance(resolved, Assembly):
            resolved.verify(root)
            report["assembly"] = resolved.report
        # 原生工具可能在工作目录写缓存，仅发布本轮已核验的文件。
        release = Path(tmp) / "verified"
        release.mkdir()
        for path in paths:
            (stage / path.name).rename(release / path.name)
        publish_hardware(release, hardware)
        report["files"] = fingerprints(root)
    return {**report, "operation": "publish_hardware", "source": str(source)}
