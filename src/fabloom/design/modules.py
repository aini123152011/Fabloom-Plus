"""将固定版本的电路组合为单页计划、采购清单和跨编辑器验收依据。"""

import json
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field

from ..adapters.easyeda.netlist import Page
from ..core import Name, StrictModel, combined_status
from ..core.storage import publish_directory, write_json
from ..engineering.feasibility import Demand
from ..engineering.interfaces import Port, check_interfaces
from ..models.schematic import Divider, Drawing, TitleBlock, Zone
from ..sourcing.budget import CostPlan
from ..sourcing.catalog import Catalog, refresh_catalogs
from ..sourcing.cost import price_batch
from ..sourcing.modules import merge_catalogs
from ..sourcing.providers import Provider
from ..workspace.library import library_root, record_digest
from .blocks import Composition, Instance
from .library import Asset, ModuleKey, load_asset, pin_map
from .workflow import DesignInputs, candidate_directory


class SheetTarget(StrictModel):
    """在嘉立创专业版中定位单页原理图。

    Attributes:
        project: 目标工程名称。
        project_uuid: 可选的专业版工程编号。
        document: 原生图页编号。
        board: 同步 PCB 后填入的原生板编号。
    """

    project: Name
    project_uuid: Name | None = None
    document: Name
    board: Name | None = None


class Placement(Instance):
    """带占板区域估算的原理图实例。

    Attributes:
        row: 占板估算的排列行号，默认所有模块横向排成一行。
    """

    row: int = Field(default=0, ge=0, strict=True)


class AssemblyPlan(StrictModel):
    """通过版本标识引用工作区内的电路。

    Attributes:
        modules: 计划内名称到固定版本的映射。
        instances: 原理图实例和占板估算行号。
        external: 直接与板外相连的目标网名。
        easyeda: 目标专业版的原生文档定位信息，省略时只生成通用计划。
        paper: 图纸规格，默认 A4。
        title_block: 整页标题栏。
        zones: 额外的功能分区框。
        dividers: 额外的模块分隔线。
    """

    modules: dict[Name, ModuleKey] = Field(min_length=1)
    instances: list[Placement] = Field(min_length=1)
    external: list[Name] = []
    easyeda: SheetTarget | None = None
    paper: Literal["A5", "A4", "A3"] = "A4"
    title_block: TitleBlock | None = None
    zones: list[Zone] = []
    dividers: list[Divider] = []


@dataclass
class Assembly:
    """由同一批模块数据计算的绘图、计价与检查结果。

    Attributes:
        drawing: 展开的绘图计划。
        catalog: 按订货编号合并的采购清单。
        demand: 整板输入需求与空间估值。
        report: 版本来源、布局要求、接口判定和待复核项。
        page: 可选的专业版逐脚清单。
    """

    drawing: Drawing
    catalog: Catalog
    demand: Demand
    report: dict
    page: Page | None

    def verify(self, project: Path) -> None:
        """核验长时间运行的编辑器检查或询价所依赖的版本。

        Args:
            project: 本次选择模块库的工程或目录。

        Raises:
            ValueError: 工作区、资产内容或来源证据发生变化。
        """
        root = library_root(project)
        if root is None:
            raise ValueError("核验期间模块库已移除。")
        for key, source in self.report["sources"].items():
            item = load_asset(root, key)
            if (
                item.state(root) != source["state"]
                or record_digest(item.model_dump(mode="json")) != source["digest"]
            ):
                raise ValueError(f"核验期间模块 {key} 或来源证据发生变化。")

    def require_valid(self) -> None:
        """阻止使用存在连接冲突或原生依据失效的计划。

        Raises:
            ValueError: 模块边界或证据检查失败。
        """
        if self.report["issues"]:
            raise ValueError(" ".join(self.report["issues"]))


def _boundaries(
    plan: AssemblyPlan, assets: dict[str, Asset]
) -> tuple[Demand, dict, list[str], list[str]]:
    """按目标网络核对公开端口，按模块占板包络计算行宽及总高。

    Args:
        plan: 已通过位号和网络映射检查的组合计划。
        assets: 按计划内名称索引的模块。

    Returns:
        电气与空间需求、逐网报告、冲突和缺项。
    """
    widths: dict[int, Decimal] = defaultdict(Decimal)
    heights: dict[int, Decimal] = defaultdict(Decimal)
    networks: dict[str, list[Port]] = defaultdict(list)
    private: set[str] = set()
    conflicts = []
    for instance in plan.instances:
        spec = assets[instance.block].spec
        widths[instance.row] += spec.width_mm
        heights[instance.row] = max(heights[instance.row], spec.height_mm)
        if len(set(instance.nets.values())) != len(instance.nets):
            conflicts.append(f"{instance.block} 内部的不同网络被短接。")
        for net, target in instance.nets.items():
            port = spec.ports.get(net)
            if target in private or not port and target in networks:
                conflicts.append(f"内部网络 {target} 与其他网络重名，请独立映射。")
            if port:
                networks[target].append(port)
            else:
                private.add(target)
    if unknown := set(plan.external) - networks.keys():
        conflicts.append(f"外部网络未声明模块端口 {sorted(unknown)}。")
    demand, interfaces, issues, missing = check_interfaces(networks, set(plan.external))
    demand.width_mm = max(widths.values())
    demand.height_mm = sum(heights.values(), Decimal(0))
    return demand, interfaces, conflicts + issues, missing


def assemble(project: Path, plan: AssemblyPlan) -> Assembly:
    """在目标工作区展开并核验模块组合。

    Args:
        project: 使用模块的产品或计划所在目录。
        plan: 含版本引用与全部实例的计划。

    Returns:
        供方案初筛、原生核验和整批询价复用的结果。

    Raises:
        ValueError: 工作区、版本、映射或采购条件无效。
    """
    root = library_root(project)
    if root is None:
        raise ValueError("请先在当前工作区发布模块。")
    if {item.block for item in plan.instances} != plan.modules.keys():
        raise ValueError("组合计划中的模块名称与实例引用不一致。")
    versions = {key: load_asset(root, key) for key in dict.fromkeys(plan.modules.values())}
    assets = {name: versions[key] for name, key in plan.modules.items()}
    drawing = Composition(
        blocks={name: asset.drawing for name, asset in assets.items()},
        instances=list(plan.instances),
        paper=plan.paper,
        title_block=plan.title_block,
        zones=plan.zones,
        dividers=plan.dividers,
    ).expand()
    demand, interfaces, issues, missing = _boundaries(plan, assets)
    catalog = merge_catalogs([(assets[item.block].catalog, item.refs) for item in plan.instances])
    sources = {}
    reviews = []
    for key, asset in versions.items():
        state = asset.state(root)
        if state == "stale":
            issues.append(f"{key} 的原生核验证据已过期。")
        if state == "reference":
            reviews.append(f"{key} 是参考模板，请核对原生连接和工况。")
        sources[key] = {
            "state": state,
            "digest": record_digest(asset.model_dump(mode="json")),
            "source": asset.source,
            "eda": asset.eda,
            "layout": asset.spec.layout,
            "ports": asset.spec.model_dump(mode="json")["ports"],
            "captured": asset.catalog.captured.isoformat(),
            "assumptions": asset.catalog.assumptions,
        }
    page = None
    if plan.easyeda:
        page = Page(
            **plan.easyeda.model_dump(),
            components={
                part.reference: part.properties.get("LCSC")
                for part in drawing.parts
                if not part.reference.startswith("#")
            },
            pins=pin_map(drawing, True),
        )
    states = set()
    if issues:
        states.add("fail")
    if missing:
        states.add("missing")
    if reviews:
        states.add("manual_review")
    status = combined_status(states)
    report = {
        "status": status,
        "sources": sources,
        "interfaces": interfaces,
        "demand": demand.model_dump(mode="json"),
        "issues": issues,
        "missing": missing,
        "manual_review": reviews,
        "plan": plan.model_dump(mode="json"),
    }
    return Assembly(drawing, catalog, demand, report, page)


def resolve_plan(data: object, directory: Path) -> Drawing | Assembly:
    """区分原有单页、内联组合和工作区模块计划。

    Args:
        data: 从 JSON 解析的计划。
        directory: 目标产品目录，独立预览时采用计划所在目录。

    Returns:
        已校验的单页或完整模块组合。
    """
    if isinstance(data, dict) and "modules" in data:
        return assemble(directory, AssemblyPlan.model_validate(data))
    if isinstance(data, dict) and "blocks" in data:
        return Composition.model_validate(data).expand()
    return Drawing.model_validate(data)


def read_drawing(plan: Path) -> Drawing:
    """读取普通单页计划或包含模块的组合计划。

    Args:
        plan: UTF-8 JSON 绘图计划。

    Returns:
        经过端点检查的单页计划。
    """
    result = resolve_plan(json.loads(plan.read_bytes()), plan.parent)
    if isinstance(result, Assembly):
        result.require_valid()
        return result.drawing
    return result


def compose_drawing(
    plan: Path,
    output: Path | None = None,
    quantity: int = 5,
    project: Path | None = None,
    online: bool = False,
    provider: Provider = Provider.LCSC,
) -> dict:
    """展开模块并预估整批成本，用 --output 将结果发布到新目录。

    Args:
        plan: 普通绘图计划、内联组合或工作区模块组合计划。
        output: 可选的新目录，保存计划和可用的清单与核算依据。
        quantity: 模块组合的试算板数，默认 5 块。
        project: 加载目标产品的模块库及成本契约，省略时按计划所在工作区试算。
        online: 为真时用嘉立创国内接口刷新模块组合清单。
        provider: 默认商城自购，代贴选 jlc-smt。

    Returns:
        展开的原理图、接口、用量与成本，原生连接和图面仍需复核。
    """
    directory = project or plan.parent
    inputs = DesignInputs(plan)
    if output is not None and output.exists():
        raise FileExistsError(f"发布目标已存在 {output}")
    if quantity <= 0:
        raise ValueError("批量须为正整数。")
    result = resolve_plan(json.loads(plan.read_bytes()), directory)
    if online and not isinstance(result, Assembly):
        raise ValueError("在线询价需要带 modules 的组合计划。")
    drawing = result.drawing if isinstance(result, Assembly) else result
    documents = {"drawing": drawing.model_dump(mode="json")}
    status = "manual_review"
    if isinstance(result, Assembly):
        catalog = result.catalog
        budget = (
            CostPlan.load(project, catalog.currency)
            if project
            else CostPlan(currency=catalog.currency)
        )
        if online:
            result.require_valid()
            catalog = refresh_catalogs({"assembly": catalog}, provider)["assembly"]
        cost = price_batch(catalog, None, quantity, None, budget.loss_percent, plan=budget)
        documents.update(
            assembly=result.report, sourcing=catalog.model_dump(mode="json"), cost=cost
        )
        if result.page:
            documents["easyeda"] = result.page.model_dump(mode="json", exclude_none=True)
        status = combined_status({status, result.report["status"], cost["status"]})
    if online and output is None and isinstance(result, Assembly):
        inputs.verify()
        result.verify(directory)
    report = {"status": status, **documents}
    if output is not None and status != "fail":
        with candidate_directory(output) as stage:
            stage.mkdir()
            for name, doc in documents.items():
                write_json(stage / f"{name}.json", doc)
            inputs.verify()
            if isinstance(result, Assembly):
                result.verify(directory)
            publish_directory(stage, output)
        report["output"] = str(output.resolve())
    return report
