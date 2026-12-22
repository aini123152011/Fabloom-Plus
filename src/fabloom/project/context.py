"""读取产品定义、原生文件和契约，按启用模块初始化工程。"""

import json
import tempfile
from collections.abc import Collection
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator

from ..adapters.backend import Backend, EdaKind, backend_for
from ..core import StrictModel, digest
from ..core.storage import publish_directory, write_json
from ..models.delivery import ARTIFACT_CONTRACTS, MODULES, ModuleName, module_names

_TEMPLATES: dict[str, dict | str] = {
    ARTIFACT_CONTRACTS["firmware"]: {"pins": []},
    ARTIFACT_CONTRACTS["enclosure"]: {"width_mm": None, "height_mm": None, "holes": []},
    ARTIFACT_CONTRACTS["software"]: "# 通信协议",
}
CONTRACT_NAMES = (
    *_TEMPLATES,
    "constraints.json",
    "cost.json",
    "easyeda.json",
)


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
    eda: EdaKind = "kicad"
    modules: list[ModuleName] = ["hardware"]
    pending: list[str] = []

    @field_validator("modules")
    @classmethod
    def require_hardware(cls, modules: list[ModuleName]) -> list[ModuleName]:
        """校验所有产品都包含硬件设计。

        Args:
            modules: 配置中声明的模块。

        Returns:
            已核对的模块列表。

        Raises:
            ValueError: 缺少硬件模块。
        """
        if "hardware" not in modules:
            raise ValueError("当前版本需要启用 hardware 模块。")
        return modules


def contract_templates(project: Path, modules: Collection[str]) -> dict[Path, bytes]:
    """为初始化和后续启用模块提供同一套起始契约。

    Args:
        project: 产品目录。
        modules: 本次要创建的模块。

    Returns:
        契约路径与 UTF-8 模板内容。
    """
    templates = {}
    for module, filename in ARTIFACT_CONTRACTS.items():
        if module in modules:
            data = _TEMPLATES[filename]
            text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
            templates[project / "contracts" / filename] = (text + "\n").encode()
    return templates


def initialize(
    root: Path,
    name: str | None = None,
    full: bool = False,
    eda: EdaKind = "kicad",
    module: list[str] | None = None,
) -> dict:
    """创建硬件产品，可重复 --module 添加交付模块，--full 启用全部。工作区接入用 fabloom setup。

    Args:
        root: 新产品目录，可以是已有的空目录。
        name: 原生工程名称，默认取目录名。
        full: 同时开启仿真、固件、外壳和配套软件模块。
        eda: 编辑器类型，默认 kicad，嘉立创 EDA 专业版使用 easyeda。
        module: 附加模块，默认仅启用硬件，与 full 互斥。

    Returns:
        工程位置和产品配置。

    Raises:
        ValueError: 目录已有内容或名称无效。
    """
    root = root.resolve()
    if full and module:
        raise ValueError("--full 与 --module 只能选择一项。")
    modules = list(MODULES) if full else module_names(["hardware", *(module or [])])
    product = Product(name=name or root.name, eda=eda, modules=modules)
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
            "spec.md": (
                f"# {product.name} 产品规格\n\n## 供电和负载\n\n## 接口和尺寸\n\n"
                "## 成本目标\n\n记录样板和量产数量、币种、单板物料上限、装配方式和整批预算。\n\n"
                "## 验收条件\n"
            ),
            "decisions.md": "# 设计决策与依据\n",
            "architecture.md": (
                f"# {product.name} 系统架构\n\n## 功能模块和边界\n\n"
                "## 供电与信号路径\n\n## 机械和跨端接口\n"
            ),
            "AGENTS.md": (
                "# 产品工程规范\n\n在产品目录运行 fabloom continue，按用户本轮要求和 product.json 的 modules 选择任务。"
                "按返回的 context_command 读取资料，只加载当前阶段的 skills。仅做硬件时给 continue、context、impact、stage-check 都加 --only hardware。"
                "交接前用 stage-check 复核并用 task update 记录证据和待办。\n\n"
                "先读规格、决策、契约和原生工程。修改前保存快照，同一 EDA 文档只允许一个写入者。"
                "保存后重读网表，运行 ERC、适用的 DRC 和视觉复核，记录遗留事项。\n"
            ),
        }.items():
            (stage / filename).write_text(text, encoding="utf-8")
        for path, content in contract_templates(stage, modules).items():
            path.write_bytes(content)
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
    return Product.model_validate_json((root / "product.json").read_bytes())


def backend_at(root: Path) -> Backend:
    """按当前产品声明选择原生编辑器。

    Args:
        root: 产品根目录。

    Returns:
        绑定工程目录和产品名称的 EDA 后端。
    """
    product = product_at(root)
    return backend_for(root, product.name, product.eda)


def sources(root: Path) -> tuple[Path, Path]:
    """定位同名原理图与电路板。

    Args:
        root: 产品根目录。

    Returns:
        原理图和 PCB 的绝对路径，允许尚未创建。
    """
    return backend_at(root).sources()


def get_project_context(
    project: Path,
    *,
    contract_names: tuple[str, ...] = CONTRACT_NAMES,
    selected: Collection[str] | None = None,
) -> dict[str, Any]:
    """读取当前产品的规格、决策、待办、契约和磁盘文件指纹。

    Args:
        project: 含 product.json 的产品根目录。
        contract_names: 本轮需要解析的契约名，默认读取全部已知契约。
        selected: 本轮选取的模块，默认使用产品配置。

    Returns:
        产品上下文和原生文件摘要，契约按文件名索引。
    """
    product = product_at(project)
    modules = product.modules if selected is None else selected
    required = {name for module, name in ARTIFACT_CONTRACTS.items() if module in modules}
    contracts = {}
    for name in CONTRACT_NAMES:
        if name not in contract_names:
            continue
        if name == "protocol.md" and not {"firmware", "software"}.intersection(modules):
            continue
        path = project / "contracts" / name
        if path.is_file():
            text = path.read_text(encoding="utf-8-sig")
            value = json.loads(text) if name.endswith("json") else text
            # 停用模块时忽略初始化生成的空模板，仍核对 PCB 共用的实填引脚和机械约束。
            if (
                name not in required
                and name in _TEMPLATES
                and (value.strip() if isinstance(value, str) else value) == _TEMPLATES[name]
            ):
                continue
            contracts[name] = value
    architecture = project / "architecture.md"
    return {
        "product": product.model_dump(),
        "architecture": architecture.read_text(encoding="utf-8-sig")
        if architecture.is_file()
        else None,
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


def design_inputs(project: Path) -> dict[str, str]:
    """冻结原生设计回读涉及的产品配置、文档和逐脚清单。

    Args:
        project: 产品根目录。

    Returns:
        本轮输入的相对路径和内容指纹，兼容仅含原生文件与配置的产品。
    """
    files = fingerprints(project)
    files["product.json"] = digest(project / "product.json")
    manifest = project / "contracts/easyeda.json"
    if manifest.is_file():
        files["contracts/easyeda.json"] = digest(manifest)
    return files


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
    backend = backend_at(project)
    return read_design(backend, fingerprints(project), include_fills)


def read_design(backend: Backend, files: dict[str, str], include_fills: bool) -> dict[str, Any]:
    """读取选定的原生工程，并核实回读结果与起点版本一致。

    Args:
        backend: 本轮产品选定的编辑器后端。
        files: 回读开始前取得的硬件文件指纹。
        include_fills: 是否展开实填铜几何。

    Returns:
        带原生文件指纹的网表与板数据。

    Raises:
        ValueError: 回读期间硬件文件发生变化。
    """
    schematic, pcb = backend.inspect(include_fills)
    if files != fingerprints(backend.root):
        raise ValueError("采集时原生工程发生变化，请保存后重新读取。")
    return {"product": backend.name, "files": files, "schematic": schematic, "board": pcb}
