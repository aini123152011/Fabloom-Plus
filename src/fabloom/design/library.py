"""发布并检索可追溯的工作区电路模块。"""

from contextlib import nullcontext
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from ..core import Name, StrictModel, digest
from ..core.storage import local_file, writer
from ..engineering.feasibility import Positive
from ..engineering.interfaces import Port
from ..models.schematic import Drawing, ModuleDrawing
from ..project import inspect_design, product_at
from ..project.context import design_inputs
from ..sourcing.budget import CostPlan
from ..sourcing.catalog import Catalog
from ..sourcing.cost import price_batch
from ..sourcing.modules import module_catalog
from ..verification.native import erc
from ..workspace.files import _read
from ..workspace.library import MODULES, library_root, load_record, record_digest, save_record
from .workflow import DesignInputs

ModuleKey = Annotated[
    str, Field(pattern=r"^[a-z][a-z0-9_-]{0,62}@[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}$")
]


class ModuleSpec(StrictModel):
    """可复用电路的定义与来源。

    Attributes:
        key: 含固定三段版本的标识，例如 sensor@1.0.0。
        title: 功能名称。
        tags: 便于检索的用途和器件标签。
        drawing: 单页模块计划，相对于来源工程。
        catalog: 采购清单，相对于来源工程，默认 sourcing.json。
        ports: 公开网名与方向、电压和电流约束。
        width_mm: 含预留空间的模块占板宽度，单位 mm。
        height_mm: 含预留空间的模块占板高度，单位 mm。
        layout: 布局、布线和净空要求。
    """

    key: ModuleKey
    title: Name
    tags: list[Name] = []
    drawing: Name
    catalog: Name = "sourcing.json"
    ports: dict[Name, Port] = Field(min_length=1)
    width_mm: Positive
    height_mm: Positive
    layout: list[Name] = Field(min_length=1)


class Asset(StrictModel):
    """版本固定的电路资产。原生核验范围限于器件、连接和 ERC。

    Attributes:
        spec: 发布时的模块定义。
        drawing: 独立的原理图计划。
        catalog: 已核对位号的模块采购快照。
        source: 来源产品相对工作区的位置。
        eda: 来源编辑器。
        files: 原生检查依赖的文件及摘要。
        erc: 原生电气规则检查记录，参考模板为空。
    """

    spec: ModuleSpec
    drawing: ModuleDrawing
    catalog: Catalog
    source: Name
    eda: Literal["kicad", "easyeda"]
    files: dict[Name, Name]
    erc: dict | None

    def state(self, root: Path) -> str:
        """检查原生核验依据是否仍有效。

        Args:
            root: 所属工作区。

        Returns:
            参考模板、原生网表及 ERC 已核验或证据已过期。
        """
        if self.erc is None:
            return "reference"
        try:
            project = local_file(root, self.source)
            if library_root(project) == root and self.files == _evidence(project, self.eda):
                return "native_checked"
        except (ValueError, OSError):
            pass
        return "stale"


def _evidence(project: Path, eda: str) -> dict[str, str]:
    """冻结原生检查和独立清单的输入。

    Args:
        project: 来源产品根目录。
        eda: 来源编辑器。

    Returns:
        相对路径与字节摘要，专业版同时记录原生检查报告。
    """
    files = design_inputs(project)
    if eda == "easyeda":
        files["audit/easyeda.json"] = digest(local_file(project, "audit/easyeda.json"))
    return files


def pin_map(drawing: Drawing, easyeda: bool) -> dict[str, str | None]:
    """按目标编辑器的网名约定展开所有实体引脚。

    Args:
        drawing: 已核对位号与网络的绘图计划。
        easyeda: 专业版使用去掉 KiCad 局部作用域前缀的网名。

    Returns:
        位号和脚号到网名的映射，显式悬空脚为 null。

    Raises:
        ValueError: 去掉前缀后出现空网名或同名短接。
    """
    names = {net: net.removeprefix("/") if easyeda else net for net in drawing.nets}
    if not all(names.values()) or len(set(names.values())) != len(names):
        raise ValueError("转换原生网名后出现空网名或同名冲突。")
    pins: dict[str, str | None] = {
        pin: names[net] for net, group in drawing.nets.items() for pin in group
    }
    pins.update({pin: None for pin in drawing.no_connect if not pin.startswith("#")})
    return pins


def _verify_native(project: Path, spec: ModuleSpec, drawing: Drawing, easyeda: bool) -> dict:
    """对照来源工程的实装器件、完整引脚和跨模块连接。

    Args:
        project: 来源产品根目录。
        spec: 含公开网络的模块定义。
        drawing: 来源图中的模块计划。
        easyeda: 是否使用专业版原生文档和 ENET。

    Returns:
        当前版本通过的原生 ERC 记录。

    Raises:
        ValueError: 原生检查或回读失败、模块与原生器件和连接不符。
    """
    result = erc(project)
    if result.get("status") != "pass":
        raise ValueError(f"请先通过来源工程原生 ERC 检查 {result}。")
    sheet = inspect_design(project)["schematic"]
    if (
        not sheet
        or easyeda
        and (sheet.get("verification", {}).get("status") != "pass" or sheet.get("instances") != [])
    ):
        raise ValueError("请核对来源工程的原生文档、制造网表与独立清单。")
    refs = set()
    for part in drawing.parts:
        if part.reference.startswith("#"):
            continue
        refs.add(part.reference)
        actual = sheet["components"].get(part.reference)
        fields = {k.lower(): v for k, v in part.properties.items()}
        if not easyeda:
            fields.update(part.model_dump(include={"value", "symbol", "footprint"}))
        if (
            not actual
            or any(actual.get(k) != v for k, v in fields.items())
            or actual.get("lcsc") != fields.get("lcsc")
        ):
            raise ValueError(f"{part.reference} 的原生器件与模块计划不符。")
    exported = {key.removeprefix("/") if easyeda else key for key in spec.ports}
    observed: dict[str, str | None] = {}
    for net, pins in sheet["nets"].items():
        selected = [pin for pin in pins if pin.partition(".")[0] in refs]
        if selected and len(selected) != len(pins) and net not in exported:
            raise ValueError(f"{net} 跨越模块边界，请声明端口。")
        floating = not easyeda and net.startswith("unconnected-(") and len(pins) == 1
        observed.update({pin: None if floating else net for pin in selected})
    if easyeda:
        for pin in sheet["functions"]:
            if pin.partition(".")[0] in refs:
                observed.setdefault(pin, None)
    if observed != pin_map(drawing, easyeda):
        raise ValueError("模块的引脚或网络与原生网表不符。")
    return result


def load_asset(root: Path, key: str) -> Asset:
    """按精确版本读取通过摘要核验的电路。

    Args:
        root: 工作区根目录。
        key: 模块标识及版本。

    Returns:
        内容和文件名一致的模块。

    Raises:
        ValueError: 版本格式无效、文件被替换或证据损坏。
    """
    key = TypeAdapter(ModuleKey).validate_python(key)
    item = load_record(root, f"{MODULES}/{key}.json", Asset)
    if item.spec.key != key:
        raise ValueError(f"模块标识与文件名不一致 {key}。")
    return item


def publish_module(
    project: Path, spec: Path, workspace: Path | None = None, reference: bool = False
) -> dict:
    """发布固定版本的电路，默认核验原生网表和 ERC，--reference 仅发布参考模板。

    Args:
        project: 持有原始图纸及报价的产品目录。
        spec: 模块定义文件。
        workspace: 默认最近工作区，首次可指定工程的上级目录。
        reference: 仅校验计划与清单，留待原生复核。

    Returns:
        模块标识、内容指纹和实际核验状态。相同版本重复发布保留原记录。

    Raises:
        ValueError: 工作区、来源证据或版本不匹配。
    """
    project = project.resolve()
    root = library_root(project, workspace)
    if root is None:
        raise ValueError("请用 --workspace 指定本产品所在的工作区。")
    with (
        writer(project, hardware=not reference),
        writer(root, hardware=False) if project != root else nullcontext(),
    ):
        original = DesignInputs(project / "product.json", spec)
        definition = ModuleSpec.model_validate_json(spec.read_bytes())
        plan = local_file(project, definition.drawing)
        source = local_file(project, definition.catalog)
        inputs = DesignInputs(plan, source)
        drawing = ModuleDrawing.model_validate_json(plan.read_bytes())
        for name, pins in drawing.nets.items():
            if len(pins) == 1 and name not in definition.ports:
                raise ValueError(f"单引脚网络 {name} 必须声明为端口。")
        if extra := definition.ports.keys() - drawing.nets.keys():
            raise ValueError(f"端口引用了不存在的网络 {sorted(extra)}。")
        catalog = module_catalog(Catalog.model_validate_json(source.read_bytes()), drawing)
        eda = product_at(project).eda
        files = {} if reference else _evidence(project, eda)
        check = (
            None if reference else _verify_native(project, definition, drawing, eda == "easyeda")
        )
        asset = Asset(
            spec=definition,
            drawing=drawing,
            catalog=catalog,
            source=project.relative_to(root).as_posix(),
            eda=eda,
            files=files,
            erc=check,
        )
        original.verify()
        inputs.verify()
        if not reference and files != _evidence(project, eda):
            raise ValueError("发布期间原生证据发生变化，请重新核验。")
        path = f"{MODULES}/{definition.key}.json"
        created = _read(root, path) is None
        if created:
            save_record(root, path, asset, None)
        elif load_asset(root, definition.key) != asset:
            raise ValueError(f"模块 {definition.key} 已发布不同内容，请递增版本。")
    return {
        "status": "manual_review" if reference else "pass",
        "key": definition.key,
        "state": asset.state(root),
        "created": created,
        "path": str(root / path),
        "digest": record_digest(asset.model_dump(mode="json")),
    }


def list_modules(project: Path, query: str = "", details: bool = False) -> dict:
    """按标识、用途、接口或料号检索模块，--details 展开计划、清单与证据。

    Args:
        project: 产品或工作区目录。
        query: 忽略大小写的关键词，默认全部。
        details: 是否附上完整版本记录。

    Returns:
        模块摘要、一块板对应的参考物料金额及损坏记录的诊断。
    """
    root = library_root(project)
    rows: list[dict] = []
    warnings: list[str] = []
    if root:
        for path in sorted((root / MODULES).glob("*.json")):
            try:
                asset = load_asset(root, path.stem)
            except (OSError, ValueError):
                warnings.append(f"模块记录 {path.name} 无法核实。")
                continue
            spec = asset.spec
            keywords = [spec.key, spec.title, *spec.tags, *spec.ports, *asset.catalog.offers]
            keywords.extend(port.kind for port in spec.ports.values())
            keywords.extend(item.mpn for item in asset.catalog.offers.values())
            if query and not any(query.casefold() in word.casefold() for word in keywords):
                continue
            price = price_batch(
                asset.catalog, None, 1, None, plan=CostPlan(currency=asset.catalog.currency)
            )
            row = spec.model_dump(mode="json", exclude={"drawing", "catalog"})
            row.update(
                state=asset.state(root),
                source=asset.source,
                eda=asset.eda,
                currency=asset.catalog.currency,
                captured=asset.catalog.captured.isoformat(),
                bom_per_board=price["bom_per_board"],
            )
            if details:
                row["record"] = asset.model_dump(mode="json")
            rows.append(row)
    return {"modules": rows, "module_warnings": warnings}
