"""核对候选料的电气条件、封装和采购成本，比较可行的替代组合。"""

import json
from datetime import datetime
from decimal import Decimal
from itertools import product
from math import prod
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field

from ..core import Name, StrictModel
from ..engineering.electrical import check_electrical
from ..models import Constraints, PinMap
from ..models.documents import Citation, Document, parameter_row
from ..models.evidence import Report
from ..project import inspect_design
from ..project.registry import registered_constraints
from .budget import CostPlan, Mode
from .catalog import Catalog, Offer
from .cost import batch_terms, price_batch
from .datasheets import verify_document
from .evidence import verify_sources
from .providers import Provider


class Alternative(StrictModel):
    """替代一种订货编号的全部位号，保留技术审核依据。

    Attributes:
        replaces: 基准清单中被替代的订货编号。
        offer: 候选报价，位号由原清单继承。
        footprint: 已复核的原生封装标识。
        pinout: 引脚兼容性核对依据，空值表示待核对。
        electrical: 电气、精度和热设计核对依据，空值表示待核对。
        restrictions: 阻止直接替换的具体差异。
        document: 可选的候选型号手册，替换已登记手册的器件时必填。
        citations: 候选料手册中分别以 pinout、electrical 索引的证据。
        parameters: 原契约参数编号到候选料原厂参数行的映射，按位号独立核验。
    """

    replaces: Name
    offer: Offer
    footprint: Name
    pinout: Name | None = None
    electrical: Name | None = None
    restrictions: list[Name] = []
    document: Document | None = None
    citations: dict[Literal["pinout", "electrical"], Citation] = {}
    parameters: dict[Name, Citation] = {}


class Options(StrictModel):
    """与基准清单同时采集的替代料报价。

    Attributes:
        captured: 报价采集时间。
        currency: 基准币种。
        candidates: 以订货编号索引的替代方案。
        supplier_fees: 每家供应商整单固定费用，同一供应商只收一次。LCSC 默认零，其余待询。
        assumptions: 补充报价来源和推演条件，标记演算用假设。
        provider: 同轮线上候选的报价渠道，本地历史清单可省略。
    """

    captured: datetime
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    candidates: dict[Name, Alternative] = Field(min_length=1)
    supplier_fees: dict[Name, Annotated[Decimal, Field(ge=0)] | None] = {}
    assumptions: Name | None = None
    provider: Provider | None = None


def apply_choices(
    data: Catalog, sheet: dict, selected: dict[str, Alternative]
) -> tuple[Catalog, dict]:
    """按原始位号一次应用全部选择，避免替代链误改已转移的位号。

    Args:
        data: 已核对的原生基准报价。
        sheet: 原生网表，供核对保留物料与候选属性。
        selected: 已核验、替换目标互斥的候选编号与报价。

    Returns:
        独立的推演报价及用于复算的器件字段副本。

    Raises:
        ValueError: 同一订货编号的价格或制造属性不一致。
    """
    proposed = data.model_copy(deep=True)
    parts = sheet["components"].copy()
    for option in selected.values():
        del proposed.offers[option.replaces]
    for code, option in selected.items():
        offer = option.offer
        if existing := data.offers.get(code):
            if existing.model_dump(exclude={"refs"}) != offer.model_dump(exclude={"refs"}):
                raise ValueError(f"{code} 已有不同的报价或厂商。")
        refs = data.offers[option.replaces].refs
        if code in proposed.offers:
            proposed.offers[code].refs.extend(refs)
        else:
            proposed.offers[code] = offer.model_copy(update={"refs": list(refs)})
        for ref in refs:
            parts[ref] = dict(parts[ref], mpn=offer.mpn, manufacturer=offer.manufacturer)
            if offer.supplier == "LCSC":
                parts[ref]["lcsc"] = code
            else:
                parts[ref].pop("lcsc", None)
    return proposed, {**sheet, "components": parts}


def manual_parameters(spec: Constraints) -> set[str]:
    """收集替代后需要重新核对拓扑、引脚或应用条件的证据编号。

    Args:
        spec: 原方案的手册和执行约束。

    Returns:
        供电范围与额定值之外实际参与约束的证据编号。
    """
    keys: set[str] = set()
    if electrical := spec.electrical:
        keys.update(item.evidence for item in electrical.pinmux.values())
        keys.update(item.evidence for item in electrical.bias)
        for group in (electrical.logic, electrical.regulators, electrical.clamps):
            for pair in group:
                keys.update(pair.evidence)
    if spec.routing:
        for requirements in spec.routing.model_dump().values():
            keys.update(item["evidence"] for item in requirements)
    return keys


def selection_evidence(
    spec: Constraints,
    sheet: dict,
    selected: dict[str, Alternative],
    data: Catalog,
    assignments: list[dict],
    documents: dict[str, Report],
) -> dict[str, Any]:
    """在相同应用工况下代入候选保证值，逐组合复算引脚、电压及降额预算。

    Args:
        spec: 原始手册和电气约束。
        sheet: 当前推演方案的网表和料号。
        selected: 本组合采用的候选料。
        data: 原始报价，提供目标位号。
        assignments: 原生工程引脚契约。
        documents: 同轮已核验的原料证据，按位号索引。

    Returns:
        约束的明确违例、缺项、待核项和每一项计算结果。
    """
    active = spec.model_copy(deep=True)
    report = Report(citations=active.citations)
    if not spec.documents or not spec.citations:
        report.missing.append("缺少手册或参数证据。")
    for key, citation in spec.citations.items():
        if citation.ref not in spec.documents:
            report.missing.append(f"{key} 缺少 {citation.ref} 的手册。")
    replaced: set[str] = set()
    manual = manual_parameters(spec)
    for code, option in selected.items():
        for ref in data.offers[option.replaces].refs:
            if ref not in spec.documents:
                continue
            replaced.add(ref)
            if not active.electrical or not option.document:
                report.missing.append(f"{code} 缺少 {ref} 工况或手册。")
                continue
            supplies = [s for s in active.electrical.supplies if s.pin.partition(".")[0] == ref]
            ratings = [r for r in active.electrical.ratings if r.ref == ref]
            required = {s.evidence for s in supplies} | {r.evidence for r in ratings}
            pending = sorted(k for k, v in spec.citations.items() if v.ref == ref and k in manual)
            if pending:
                report.manual_review.append(
                    f"{code} 须复核 {ref} 的复用、热、保护或布线工况 {pending}。"
                )
            if not required and not pending:
                report.missing.append(f"{ref} 缺少可计算的工况。")
            for key in sorted(required):
                original = spec.citations.get(key)
                if not original or original.ref != ref:
                    report.missing.append(f"原方案缺少 {ref} 的参数 {key}。")
                    continue
                item = option.parameters.get(key)
                if not item or item.ref != ref:
                    report.missing.append(f"{code} 缺少 {ref} 候选参数 {key}。")
                    continue
                report.citations[key] = item
                row = parameter_row(item.header, item.quote) if item.header else None
                for supply in supplies:
                    if supply.evidence != key:
                        continue
                    if row and row.unit == "V" and {"min", "max"} <= row.values.keys():
                        supply.allowed_v = (row.values["min"], row.values["max"])
                    else:
                        report.missing.append(f"{code} 的 {key} 需要可核对的最小、最大供电电压。")
                for rating in ratings:
                    if rating.evidence != key:
                        continue
                    if row and row.values.get("max", 0) > 0 and row.label == original.parameter:
                        rating.rating = row.values["max"]
                    else:
                        report.missing.append(f"{code} 的 {key} 需要同名额定值最大列。")
    for ref, evidence in documents.items():
        if ref not in replaced:
            report.issues.extend(evidence.issues)
            report.missing.extend(evidence.missing)
            report.manual_review.extend(evidence.manual_review)
    if active.electrical and any(active.electrical.model_dump().values()):
        check_electrical(active.electrical, assignments, sheet, report)
    else:
        report.missing.append("缺少电气约束。")
    return {"status": report.status, **report.model_dump(mode="json", exclude={"citations"})}


def _rank(
    costs: dict[str, Decimal], base: dict, comparisons: dict, plan: CostPlan
) -> dict[str, Any]:
    """以合格方案的采购额、瓶颈库存、贴装库别和已核验电压裕量排序。

    Args:
        costs: 合格方案的含费整批成本。
        base: 原生设计的核算与技术结果。
        comparisons: 替代组合的核验结果。
        plan: 含选型偏好及均衡型溢价上限的成本契约。

    Returns:
        排名、排序依据及各方案可核对的数值，缺少性能依据时要求复核。
    """
    best = min(costs.values(), default=Decimal(0))
    ceiling = best * (1 + plan.premium_percent / 100)
    metrics: dict[str, dict[str, Any]] = {}
    for key, amount in costs.items():
        result = base if key == "baseline" else comparisons[key]
        lines = result.get("cost", result)["lines"]
        margins = [
            item["margin_v"]
            for item in result.get("technical", {}).get("results", [])
            if item["kind"] == "supply"
        ]
        metrics[key] = {
            "total": str(amount),
            "stock_batches": min((line["stock"] // line["buy"] for line in lines), default=0),
            "non_basic": sum(line["library"] != "basic" for line in lines)
            if not plan.self_assembly
            else 0,
            "supply_margin_v": min(margins, default=None),
        }
    ranking = sorted(costs, key=costs.__getitem__)
    reason = "按含费整批支出从低到高排序。"
    pending = False
    if plan.mode == Mode.PERFORMANCE:
        pending = any(m["supply_margin_v"] is None for m in metrics.values())
        if pending:
            ranking = []
            reason = "缺少可比的已核验供电裕量，请补全推荐工作电压和实际工况。"
        else:
            ranking.sort(key=lambda key: -metrics[key]["supply_margin_v"])
            reason = "优先最大化全板最小供电裕量，裕量相同时按整批支出排序。"
    elif plan.mode == Mode.BALANCED:
        near = [key for key in ranking if costs[key] <= ceiling]
        near.sort(
            key=lambda key: (
                -min(metrics[key]["stock_batches"], 2),
                metrics[key]["non_basic"],
                -metrics[key]["supply_margin_v"]
                if metrics[key]["supply_margin_v"] is not None
                else 0,
            )
        )
        ranking = near + [key for key in ranking if costs[key] > ceiling]
        reason = (
            f"在最低合格整批费用上浮 {plan.premium_percent}% 以内，优先库存可供两批、"
            "贴装非基础料种类少、最小供电裕量大，最后比较费用。其余按费用排序。"
        )
    return {
        "mode": plan.mode.value,
        "ranking": ranking,
        "ranking_basis": reason,
        "metrics": metrics,
        "performance_pending": pending,
        "scores": {
            key: str((100 * best / cost if cost else Decimal(100)).quantize(Decimal("0.01")))
            for key, cost in costs.items()
        },
        "basis": "以满足技术、库存和已设预算的最低整批成本除以该方案整批成本，乘以 100。",
    }


def compare_parts(
    project: Path,
    alternatives: Path,
    quantity: int = 5,
    setup: str | None = None,
    loss_percent: str | None = None,
    catalog: Path | None = None,
    combine: bool = False,
    self_assembly: bool | None = None,
    bom_budget: str | None = None,
    mode: Mode | None = None,
) -> dict[str, Any]:
    """核验单项或组合替代，按整批费用、供货与工程偏好排序。

    Args:
        project: 含原生工程和采购清单的产品目录。
        alternatives: 与基准同时采集的备选报价和核对依据。
        quantity: 本批成品板数，默认五块。
        setup: 每种扩展料每批假设费用，省略时要求报价提供。
        loss_percent: 按料号向上取整的备料百分比，默认采用工程约束或零。
        catalog: 独立基准快照，默认使用产品目录的 sourcing.json。
        combine: 为真时枚举不同替换目标的组合，含基准最多 256 种。
        self_assembly: 基准与候选均按指定方式核算，省略时采用工程约束。
        bom_budget: 本次试算的单板装用物料上限，默认读取工程成本目标。
        mode: 本轮选型偏好，默认读取工程目标或使用均衡型。

    Returns:
        各单项替代的整板费用、拒绝原因和可行方案排序，缺价时暂缓推荐。

    Raises:
        ValueError: 计价参数、报价时间、币种或基准物料不一致。
    """
    data = Catalog.model_validate_json((catalog or project / "sourcing.json").read_bytes())
    options = Options.model_validate_json(alternatives.read_bytes())
    plan = CostPlan.load(project, data.currency, self_assembly, bom_budget)
    if mode:
        plan.mode = Mode(mode)
    fee, loss = batch_terms(
        quantity, setup, loss_percent if loss_percent is not None else str(plan.loss_percent)
    )
    sheet = inspect_design(project)["schematic"]
    if not sheet:
        return {"status": "missing", "reason": "缺少原生网表。"}
    return compare_offers(project, data, options, sheet, quantity, fee, loss, plan, combine)


def _candidate_reasons(
    project: Path,
    data: Catalog,
    sheet: dict,
    documented: dict[str, Document],
    code: str,
    option: Alternative,
) -> list[str]:
    """核对候选的采购渠道、替代范围和技术依据。

    Args:
        project: 工程根目录，用于定位原厂手册。
        data: 已核对原生位号的基准报价。
        sheet: 原生网表。
        documented: 基准器件已登记的原厂手册。
        code: 候选订货编号。
        option: 拟替代的物料及其核验证据。

    Returns:
        需要人工复核的原因，空列表表示可以进入试算。

    Raises:
        ValueError: 供应商、分仓或替代范围与基准不符。
    """
    original = data.offers.get(option.replaces)
    if data.provider:
        required = data.provider.warehouses
        if option.offer.supplier != "LCSC" or set(option.offer.warehouses) != required:
            raise ValueError(f"{code} 的供应商或库存与基准报价渠道不一致。")
    if (
        not original
        or not original.refs
        or option.offer.refs
        or code == "baseline"
        or code.startswith("bundle:")
        or code == option.replaces
    ):
        raise ValueError(f"{code} 的被替代料号或位号无效。")
    reasons = list(option.restrictions)
    if not option.offer.verified or not (option.pinout and option.electrical):
        reasons.append("缺少引脚或电气规格核验。")
    if (
        option.document
        or option.citations
        or option.parameters
        or set(original.refs).intersection(documented)
    ):
        if not option.document or option.document.mpn != option.offer.mpn:
            reasons.append("缺少与候选型号一致的手册。")
        elif set(option.citations) != {"pinout", "electrical"} or any(
            item.ref not in original.refs for item in option.citations.values()
        ):
            reasons.append("候选手册需同时给出目标位号的引脚和电气参数引文。")
        else:
            evidence = verify_document(
                project,
                option.document,
                {
                    **{f"citation/{k}": v for k, v in option.citations.items()},
                    **{f"parameter/{k}": v for k, v in option.parameters.items()},
                },
            )
            for diagnostics in evidence.values():
                reasons.extend(diagnostics)
    if any(sheet["components"][ref].get("footprint") != option.footprint for ref in original.refs):
        reasons.append("原生封装与已核验的候选封装不符。")
    return reasons


def _selections(groups: dict[str, list[str]], combine: bool) -> list[list[str]]:
    """按原料号分组，生成互斥的单项与组合方案。

    Args:
        groups: 原料号到已通过技术核验的候选编号列表。
        combine: 是否把多个原料号的替代方案组合试算。

    Returns:
        按单项优先顺序排列的选中编号列表。

    Raises:
        ValueError: 含基准方案在内的组合超过 256 种。
    """
    selections = [[code] for group in groups.values() for code in group]
    if combine:
        if prod(len(group) + 1 for group in groups.values()) > 256:
            raise ValueError("组合超过 256 种，请先按技术约束缩小候选范围。")
        # 每组的空选项表示沿用原料，互斥候选不会同时出现在一份采购单中。
        for picks in product(*([None, *group] for group in groups.values())):
            chosen = [item for item in picks if item is not None]
            if len(chosen) > 1:
                selections.append(chosen)
    return selections


def compare_offers(
    project: Path,
    data: Catalog,
    options: Options,
    sheet: dict,
    quantity: int,
    fee: Decimal | None,
    loss: Decimal,
    plan: CostPlan,
    combine: bool,
) -> dict[str, Any]:
    """在同一份网表和同一轮报价下核对单项或组合替代。

    Args:
        project: 工程目录，供核对约束和手册。
        data: 原生采购清单。
        options: 与基准同时采集的备选。
        sheet: 原生网表。
        quantity: 成品板数。
        fee: 每种扩展料上料费假设，空值表示待询。
        loss: 备料百分比。
        plan: 成本与选型条件。
        combine: 是否枚举可行的组合。

    Returns:
        基准与候选的成本、技术结论和排名。

    Raises:
        ValueError: 报价口径、替代关系或组合数量无效。
    """
    if (
        options.captured != data.captured
        or options.currency != data.currency
        or options.provider != data.provider
    ):
        raise ValueError("请使用同一采集时间、渠道和币种的基准与备选报价。")
    base = price_batch(data, sheet, quantity, fee, loss, options.supplier_fees, plan)
    # 只有已核对原生映射的基线才允许推演，基准缺货时仍然可查找替代品。
    if base.get("mapping_errors"):
        return {
            "status": base["status"],
            "baseline": base,
            "reason": "请先修复原理图与基准物料映射。",
        }
    comparisons: dict[str, dict[str, Any]] = {}
    spec = registered_constraints(project)
    documented = spec.documents
    technical = bool(spec.electrical or documented or spec.citations)
    assignments: list[dict] = []
    documents: dict[str, Report] = {}
    if technical:
        pinmap = project / "contracts/pinmap.json"
        if pinmap.is_file():
            assignments = PinMap.model_validate_json(
                pinmap.read_text(encoding="utf-8-sig")
            ).model_dump()["pins"]
        for ref, doc in documented.items():
            citations = {k: v for k, v in spec.citations.items() if v.ref == ref}
            documents[ref] = verify_sources(
                project, Constraints(documents={ref: doc}, citations=citations), sheet
            )
        base["technical"] = selection_evidence(spec, sheet, {}, data, assignments, documents)
    costs: dict[str, Decimal] = {}
    groups: dict[str, list[str]] = {}
    if base["status"] == "pass" and (not technical or base["technical"]["status"] == "pass"):
        costs["baseline"] = Decimal(base["known_total"])
    for code, option in options.candidates.items():
        reasons = _candidate_reasons(project, data, sheet, documented, code, option)
        if reasons:
            comparisons[code] = {
                "status": "manual_review",
                "replaces": option.replaces,
                "reasons": reasons,
            }
            continue
        groups.setdefault(option.replaces, []).append(code)
    for codes in _selections(groups, combine):
        selected = {item: options.candidates[item] for item in codes}
        proposed, mapped = apply_choices(data, sheet, selected)
        result = price_batch(proposed, mapped, quantity, fee, loss, options.supplier_fees, plan)
        key = codes[0] if len(codes) == 1 else "bundle:" + json.dumps(codes, separators=(",", ":"))
        replaced = {option.replaces: item for item, option in selected.items()}
        comparisons[key] = {
            "replaces": next(iter(replaced)) if len(codes) == 1 else replaced,
            "status": result["status"],
            "cost": result,
        }
        if technical:
            detail = selection_evidence(spec, mapped, selected, data, assignments, documents)
            comparisons[key]["technical"] = detail
            if result["status"] == "pass":
                comparisons[key]["status"] = detail["status"]
        if comparisons[key]["status"] == "pass":
            costs[key] = Decimal(result["known_total"])
            # 超预算的基准仍可作为节省额的计算依据，缺价或缺货时则不可用。
            if base["total"] is not None:
                comparisons[key]["batch_saving"] = str(Decimal(base["total"]) - costs[key])
    selection = _rank(costs, base, comparisons, plan)
    ranked = selection["ranking"]
    incomplete = base["status"] == "missing" or any(
        row.get("cost", {}).get("status") == "missing" for row in comparisons.values()
    )
    pending = technical and any(
        row.get("technical", row)["status"] in {"manual_review", "missing"}
        for row in [base, *comparisons.values()]
    )
    return {
        "status": "missing"
        if incomplete
        else "pass"
        if ranked
        else "manual_review"
        if pending or selection["performance_pending"]
        else "fail",
        "loss_percent": str(loss),
        "assumptions": options.assumptions,
        "baseline": base,
        "alternatives": comparisons,
        **selection,
        "recommendation": ranked[0] if ranked and not incomplete else None,
    }
