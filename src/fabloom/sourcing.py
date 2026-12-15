"""采集嘉立创物料快照，按唯一料号核算不同批量的采购成本。"""

import asyncio
import json
import os
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from itertools import product
from math import prod
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.types import TextContent
from pydantic import Field, ValidationError, model_validator

from .adapters.kicad.author import Name, StrictModel
from .checks import Constraints, PinMap, registered_constraints, verify_sources
from .datasheets import Citation, Document, parameter_row, verify_document
from .electrical import Report, check_electrical
from .project import inspect_design, write_json


class Offer(StrictModel):
    """同一订货编号只计算一次上料费，阶梯单价以采购件数为键。

    Attributes:
        mpn: 厂商订货型号。
        manufacturer: 生产厂商，区分同名料号。
        supplier: 报价方，默认使用原生采购清单的 LCSC。
        refs: 选用该料的全部位号，备选料留空。
        stock: 查询时可用件数，空值表示待询。
        library: 贴装库类别。
        tiers: 起始数量到单价的映射，空表表示缺价。
        moq: 最少采购数量，单位为件。
        multiple: 包装或下单数量倍数，单位为件。
        setup: 本批次该料号一次性费用，未知时采用批次设定。
        verified: 引脚、封装和电气规格是否经设计人员核对。
        source: 可追溯的供应商或手册链接。
    """

    mpn: Name
    manufacturer: Name
    supplier: Name = "LCSC"
    refs: list[Name]
    stock: int | None = Field(default=None, ge=0)
    library: Literal["basic", "extended", "other"] = "other"
    tiers: dict[int, Decimal] = {}
    moq: int = Field(default=1, ge=1)
    multiple: int = Field(default=1, ge=1)
    setup: Decimal | None = Field(default=None, ge=0)
    verified: bool = False
    source: Name

    @model_validator(mode="after")
    def validate_prices(self) -> "Offer":
        """排除无效价格档。

        Returns:
            通过校验的物料。

        Raises:
            ValueError: 阶梯起点或价格非正。
        """
        if any(q < 1 or p <= 0 for q, p in self.tiers.items()):
            raise ValueError("阶梯数量和单价必须大于零")
        return self


class Catalog(StrictModel):
    """一次报价的计价依据和物料覆盖范围。

    Attributes:
        captured: 报价采集时间。
        currency: 全表使用的单一币种。
        assumptions: 价格档、包装和费用的适用条件。
        offers: 供应商编号到报价的映射。
        excluded: 免采购的位号及原因。
    """

    captured: datetime
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    assumptions: Name
    offers: dict[Name, Offer]
    excluded: dict[Name, Name] = {}

    @model_validator(mode="after")
    def validate_source(self) -> "Catalog":
        """保证原生 BOM 中的编号可与 LCSC 字段逐项核对。

        Returns:
            通过供应商核验的基准清单。

        Raises:
            ValueError: 将其他供应商的订货编号写入了基准清单。
        """
        if any(offer.supplier != "LCSC" for offer in self.offers.values()):
            raise ValueError("其他供应商的报价请放在备选清单中，原生基准使用 LCSC 编号。")
        return self


async def query_parts(url: str, queries: list[str]) -> dict[str, list[dict]]:
    """通过 JLCPCB MCP 查询公开目录，只发送器件关键词。

    Args:
        url: Streamable HTTP 服务地址。
        queries: 关键字或订货编号，按输入顺序查询。

    Returns:
        关键词对应的原始候选记录，包括缺货候选。

    Raises:
        ValueError: 供应商查询失败或缺少结构化结果。
    """
    records = {}
    async with (
        streamablehttp_client(url) as (reader, sender, _),
        ClientSession(reader, sender) as session,
    ):
        await session.initialize()
        for query in dict.fromkeys(queries):
            result = await session.call_tool(
                "component_search", {"query": query, "source": "lcsc", "limit": 8}
            )
            if (
                result.isError
                or not result.content
                or not isinstance(result.content[0], TextContent)
            ):
                raise ValueError(f"查询失败 {query}")
            data = json.loads(result.content[0].text)
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise ValueError(f"缺少查询结果 {query}")
            if not all(isinstance(row, dict) for row in data["results"]):
                raise ValueError(f"目录返回的器件记录无效 {query}")
            records[query] = data["results"]
    return records


def refresh_prices(project: Path, output: Path) -> dict:
    """把同型号的最新库存和目录参考价写到新文件，保留旧报价用于比较。

    Args:
        project: 带采购清单的产品根目录。
        output: 尚不存在的报价文件路径。

    Returns:
        新报价的路径和更新的料号数量。

    Raises:
        ValueError: 服务不可用、币种不符、查询有歧义、厂商型号改变或报价无效。
        FileExistsError: 目标路径已有报价文件。
    """
    catalog = Catalog.model_validate_json((project / "sourcing.json").read_bytes())
    url = os.getenv("JLCPCB_MCP_URL")
    if not url or catalog.currency != "USD":
        raise ValueError("需要配置 JLCPCB_MCP_URL 并使用美元目录报价。")
    try:
        rows = asyncio.run(query_parts(url, list(catalog.offers)))
    except Exception as exc:
        raise ValueError("查询 JLCPCB MCP 失败，请核对服务连接和料号。") from exc
    for code, offer in catalog.offers.items():
        matches = [
            item
            for item in rows.get(code, [])
            if item.get("id") == code
            and item.get("name") == offer.mpn
            and item.get("manufacturer") == offer.manufacturer
        ]
        if len(matches) != 1:
            raise ValueError(f"无法唯一匹配 {code} {offer.mpn}")
        item = matches[0]
        price = item.get("price")
        stock = item.get("stock")
        if isinstance(price, bool) or isinstance(stock, bool):
            raise ValueError(f"{code} 的单价或库存为布尔值。")
        # 目录缺价时清空旧价格档，库存为零则保留，以便区分缺货和库存未知。
        values = offer.model_dump()
        values.update(
            stock=stock,
            tiers={} if price in (None, "", 0) else {1: price},
            library=item.get("library_type") or "other",
        )
        try:
            catalog.offers[code] = Offer.model_validate(values)
        except ValidationError as exc:
            raise ValueError(f"{code} 的单价、库存或贴装库类别无效。") from exc
    catalog.captured = datetime.now(UTC)
    catalog.assumptions = "嘉立创 MCP 目录单价平推，包装和上料费来自原清单，实际以订单为准。"
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(output, catalog.model_dump(mode="json"))
    return {"path": str(output.resolve()), "updated": len(catalog.offers)}


def batch_terms(
    quantity: int, setup: str | None, loss_percent: str = "0"
) -> tuple[Decimal | None, Decimal]:
    """校验基准与替代报价共用的批量参数。

    Args:
        quantity: 成品板数量，须为正整数。
        setup: 每种扩展料的一次性费用，省略时待询。
        loss_percent: 备料百分比，默认为零。

    Returns:
        上料费和备料百分比。

    Raises:
        ValueError: 参数越界、非有限或无法解析。
    """
    try:
        loss = Decimal(loss_percent)
        fee = Decimal(setup) if setup is not None else None
    except ArithmeticError as exc:
        raise ValueError("备料比例和上料费用须为十进制数。") from exc
    if (
        type(quantity) is not int
        or quantity < 1
        or not loss.is_finite()
        or not 0 <= loss <= 100
        or (fee is not None and (not fee.is_finite() or fee < 0))
    ):
        raise ValueError("批量须为正整数，备料百分比在 0 至 100 之间，上料费用须为非负有限数。")
    return fee, loss


def estimate_cost(
    project: Path, quantity: int = 5, setup: str | None = None, catalog: Path | None = None
) -> dict[str, Any]:
    """核对实物位号并计算一批板的已知物料费用和缺口。

    Args:
        project: 产品根目录。
        quantity: 本批成品板数量。
        setup: 每种扩展料的一次性费用估值，默认待询。
        catalog: 可选报价快照，默认使用产品内的 sourcing.json。

    Returns:
        逐料采购件数、缺货量、单板费用和缺失证据。报价缺项时仅提供已知小计。

    Raises:
        ValueError: 板数、费用、位号或报价配置无效。
    """
    setup_fee, _ = batch_terms(quantity, setup)
    source = catalog or project / "sourcing.json"
    if not source.is_file():
        return {"status": "missing", "reason": "缺少采购报价快照。"}
    data = Catalog.model_validate_json(source.read_bytes())
    sheet = inspect_design(project)["schematic"]
    if not sheet:
        return {"status": "missing", "reason": "需要原生网表核对清单位号。"}
    return price_batch(data, sheet, quantity, setup_fee)


def price_batch(
    data: Catalog,
    sheet: dict,
    quantity: int,
    setup_fee: Decimal | None,
    loss_percent: Decimal = Decimal(0),
    supplier_fees: dict[str, Decimal | None] | None = None,
) -> dict[str, Any]:
    """按已解析的清单与对应设计逐料计费。

    Args:
        data: 同一币种与采集时点的清单。
        sheet: 原生网表或已核准替代方案在内存中的物料映射。
        quantity: 本批板数。
        setup_fee: 每种扩展料本批上料费估值，缺省表示待询。
        loss_percent: 在执行 MOQ 和包装取整前额外备料的百分比，默认零。
        supplier_fees: 比价时按实际使用的供应商收取一次的费用，空值表示待询。

    Returns:
        每个订货编号的采购量、库存缺口、阶梯价和整板成本。
    """
    if type(quantity) is not int or quantity < 1:
        raise ValueError("批量须为正整数。")
    refs = set(data.excluded)
    mapping_errors: list[str] = []
    missing: list[str] = []
    issues: list[str] = []
    lines: list[dict[str, Any]] = []
    materials = fees = Decimal(0)
    for code, offer in data.offers.items():
        if not offer.refs:
            continue
        for ref in offer.refs:
            if ref in refs:
                raise ValueError(f"重复计算位号 {ref}")
            refs.add(ref)
            part = sheet["components"].get(ref, {})
            expected = {"mpn": offer.mpn, "manufacturer": offer.manufacturer}
            if offer.supplier == "LCSC":
                expected["lcsc"] = code
            if absent := expected.keys() - part.keys():
                missing.append(f"{ref} 缺少原生字段 {sorted(absent)}")
                mapping_errors.append(missing[-1])
            if any(part[k] != expected[k] for k in expected.keys() & part.keys()):
                issues.append(f"{ref} 的原生料号与 {code} 不符")
                mapping_errors.append(issues[-1])
        if not offer.verified:
            missing.append(f"{code} 电气和封装核验")
        needed = int(
            (quantity * len(offer.refs) * (1 + loss_percent / 100)).to_integral_value(
                rounding=ROUND_CEILING
            )
        )
        lot = offer.multiple
        buy = ((max(needed, offer.moq) + lot - 1) // lot) * lot
        tier = max((n for n in offer.tiers if n <= buy), default=0)
        price = offer.tiers.get(tier)
        fee = offer.setup
        if fee is None and offer.library == "basic":
            fee = Decimal(0)
        elif fee is None and offer.library == "extended":
            fee = setup_fee
        if price is None:
            missing.append(f"{code} 单价")
        if fee is None:
            missing.append(f"{code} 上料费")
        shortage = None if offer.stock is None else max(0, buy - offer.stock)
        if shortage is None:
            missing.append(f"{code} 库存")
        elif shortage:
            issues.append(f"{code} 短缺 {shortage} 件")
        materials += buy * (price or 0)
        fees += fee or 0
        lines.append(
            {
                "code": code,
                "mpn": offer.mpn,
                "refs": offer.refs,
                "required": needed,
                "buy": buy,
                "shortage": shortage,
                "unit": str(price) if price else None,
                "setup": str(fee) if fee is not None else None,
                "materials": str(buy * price) if price else None,
            }
        )
        if supplier_fees is not None:
            lines[-1]["supplier"] = offer.supplier
    # 制造清单保留既有成本字段和含义，只有备选推演按供应商计入整单费用。
    order_fees: dict[str, str | None] = {}
    order_total = Decimal(0)
    if supplier_fees is not None:
        for supplier in sorted({line["supplier"] for line in lines}):
            charge = supplier_fees.get(supplier, Decimal(0) if supplier == "LCSC" else None)
            order_fees[supplier] = str(charge) if charge is not None else None
            if charge is None:
                missing.append(f"{supplier} 整单费用")
            else:
                order_total += charge
    total = materials + fees + order_total
    per_board = str((total / quantity).quantize(Decimal("0.0001")))
    actual = set(sheet["components"])
    if refs - actual:
        issues.append(f"清单含多余位号 {sorted(refs - actual)}")
        mapping_errors.append(issues[-1])
    if actual - refs:
        missing.append(f"缺少报价位号 {sorted(actual - refs)}")
        mapping_errors.append(missing[-1])
    return {
        "status": "fail" if issues else "missing" if missing else "pass",
        "quantity": quantity,
        "currency": data.currency,
        "captured": data.captured.isoformat(),
        "assumptions": data.assumptions,
        "known_materials": str(materials),
        "known_setup": str(fees),
        "known_per_board": per_board,
        "per_board": None if missing or issues else per_board,
        **(
            {"supplier_fees": order_fees, "known_total": str(total)}
            if supplier_fees is not None
            else {}
        ),
        **({"mapping_errors": mapping_errors} if mapping_errors else {}),
        "issues": issues,
        "missing": missing,
        "lines": lines,
    }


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
    """

    captured: datetime
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    candidates: dict[Name, Alternative] = Field(min_length=1)
    supplier_fees: dict[Name, Annotated[Decimal, Field(ge=0)] | None] = {}
    assumptions: Name | None = None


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


def compare_parts(
    project: Path,
    alternatives: Path,
    quantity: int = 5,
    setup: str | None = None,
    loss_percent: str = "0",
    catalog: Path | None = None,
    combine: bool = False,
) -> dict[str, Any]:
    """比较单项或组合替代，按整批采购、上料和供应商费用排序。

    Args:
        project: 含原生工程和采购清单的产品目录。
        alternatives: 与基准同时采集的备选报价和核对依据。
        quantity: 本批成品板数，默认五块。
        setup: 每种扩展料每批假设费用，省略时要求报价提供。
        loss_percent: 备料百分比，默认零，按每种料分别向上取整。
        catalog: 独立基准快照，默认使用产品目录的 sourcing.json。
        combine: 为真时枚举不同替换目标的组合，含基准最多 256 种。

    Returns:
        各单项替代的整板费用、拒绝原因和可行方案排序，缺价时暂缓推荐。

    Raises:
        ValueError: 计价参数、报价时间、币种或基准物料不一致。
    """
    data = Catalog.model_validate_json((catalog or project / "sourcing.json").read_bytes())
    options = Options.model_validate_json(alternatives.read_bytes())
    if options.captured != data.captured or options.currency != data.currency:
        raise ValueError("请使用同一采集时间和币种的基准与备选报价。")
    fee, loss = batch_terms(quantity, setup, loss_percent)
    sheet = inspect_design(project)["schematic"]
    if not sheet:
        return {"status": "missing", "reason": "缺少原生网表。"}
    base = price_batch(data, sheet, quantity, fee, loss, options.supplier_fees)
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
        original = data.offers.get(option.replaces)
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
        if any(
            sheet["components"][ref].get("footprint") != option.footprint for ref in original.refs
        ):
            reasons.append("原生封装与已核验的候选封装不符。")
        if reasons:
            comparisons[code] = {
                "status": "manual_review",
                "replaces": option.replaces,
                "reasons": reasons,
            }
            continue
        groups.setdefault(option.replaces, []).append(code)
    selections = [[code] for group in groups.values() for code in group]
    if combine:
        if prod(len(group) + 1 for group in groups.values()) > 256:
            raise ValueError("组合超过 256 种，请先按技术约束缩小候选范围。")
        # 每组的空选项表示沿用原料，互斥候选不会同时出现在一份采购单中。
        for picks in product(*([None, *group] for group in groups.values())):
            chosen = [item for item in picks if item is not None]
            if len(chosen) > 1:
                selections.append(chosen)
    for codes in selections:
        selected = {item: options.candidates[item] for item in codes}
        proposed, mapped = apply_choices(data, sheet, selected)
        result = price_batch(proposed, mapped, quantity, fee, loss, options.supplier_fees)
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
            if "baseline" in costs:
                comparisons[key]["batch_saving"] = str(costs["baseline"] - costs[key])
    ranked = sorted(costs, key=lambda code: costs[code])
    incomplete = base["status"] == "missing" or any(
        row.get("cost", {}).get("status") == "missing" for row in comparisons.values()
    )
    pending = technical and any(
        row.get("technical", row)["status"] in {"manual_review", "missing"}
        for row in [base, *comparisons.values()]
    )
    best = costs[ranked[0]] if ranked else Decimal(0)
    scores = {
        key: str((100 * best / cost if cost else Decimal(100)).quantize(Decimal("0.01")))
        for key, cost in costs.items()
    }
    return {
        "status": "missing"
        if incomplete
        else "pass"
        if ranked
        else "manual_review"
        if pending
        else "fail",
        "loss_percent": str(loss),
        "assumptions": options.assumptions,
        "baseline": base,
        "alternatives": comparisons,
        "ranking": ranked,
        "scores": scores,
        "basis": "以满足技术和库存要求的最低整批成本除以该方案整批成本，乘以 100。",
        "recommendation": ranked[0] if ranked and not incomplete else None,
    }
