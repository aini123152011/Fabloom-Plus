"""在同一轮采购条件下查找成本来源、可用数量折扣和合格替代组合。"""

from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Any

import httpx

from ..project import inspect_design
from .budget import CostPlan, Mode
from .cache import query_prices
from .catalog import Catalog, Offer, apply_quote, online_catalog
from .cost import batch_terms, include_pcb, price_batch
from .providers import JlcClient, Provider
from .selection import Options, compare_offers


def _price_breaks(offer: Offer, line: dict) -> list[dict]:
    """按包装取整重新选档，估算多买后的净支出变化。

    Args:
        offer: 同一订货编号的全部价格档与采购约束。
        line: 基准采购行，包含实际件数和材料金额。

    Returns:
        各可达档位的采购量、缺货量、支出差额和可执行节省标志。
    """
    breaks = []
    quantities = {offer.purchase_quantity(start) for start in offer.tiers if start > line["buy"]}
    for buy in sorted(quantities):
        tier, unit = offer.price_at(buy)
        if unit is None:
            continue
        shortage = None if offer.stock is None else max(0, buy - offer.stock)
        materials = unit * buy
        saving = Decimal(line["materials"]) - materials if line["materials"] is not None else None
        breaks.append(
            {
                "tier": tier,
                "buy": buy,
                "unit": str(unit),
                "materials": str(materials),
                "shortage": shortage,
                "batch_saving": str(saving) if saving is not None else None,
                "saves_money": shortage == 0 and saving is not None and saving > 0,
            }
        )
    return breaks


def _opportunities(data: Catalog, base: dict, gap: Decimal | None) -> list[dict]:
    """量化单料对单板目标的影响，保留缺价与缺货信息。

    Args:
        data: 与基准成本同一轮的报价。
        base: 已核对原生位号的基准成本。
        gap: 单板超支额，报价不全时为空。

    Returns:
        按单板实装金额降序排列的询价重点，缺价项置前。
    """
    rows = []
    for line in base["lines"]:
        code = line["code"]
        amount = Decimal(line["unit"]) * len(line["refs"]) if line["unit"] is not None else None
        reduction = None
        if gap and amount and gap < amount:
            reduction = str((gap * 100 / amount).quantize(Decimal("0.01"), rounding=ROUND_CEILING))
        rows.append(
            {
                "code": code,
                "mpn": line["mpn"],
                "refs": line["refs"],
                "bom_per_board": str(amount) if amount is not None else None,
                "shortage": line["shortage"],
                "required_cut_percent": reduction,
                "price_breaks": _price_breaks(data.offers[code], line),
            }
        )
    return sorted(
        rows,
        key=lambda row: (
            row["bom_per_board"] is not None,
            -Decimal(row["bom_per_board"] or 0),
            row["code"],
        ),
    )


def _discover(rows: list[dict]) -> dict:
    """用商城搜索核查主要成本项的同型号供货线索。

    Args:
        rows: 按询价优先级排列的器件清单。

    Returns:
        前五种物料的待复核商品和接口追踪编号，搜索结果仅供准备候选清单。
    """
    matches = {}
    with httpx.Client(timeout=20) as http:
        client = JlcClient(http)
        for row in rows[:5]:
            matches[row["code"]] = [
                item for item in client.search(row["mpn"]) if item["code"] != row["code"]
            ]
    return {"status": "manual_review", "matches": matches, "traces": client.traces}


def optimize_cost(
    project: Path,
    target: str | None = None,
    quantity: int = 5,
    alternatives: Path | None = None,
    catalog: Path | None = None,
    mode: Mode | None = None,
    online: bool = False,
    provider: Provider = Provider.LCSC,
    cache: Path | None = None,
    max_age_minutes: int = 15,
    setup: str | None = None,
    loss_percent: str | None = None,
    self_assembly: bool | None = None,
    pcb_spec: Path | None = None,
    discover: bool = False,
) -> dict[str, Any]:
    """按单板物料目标分析降本空间，复核包装、库存、批量折扣和替代组合。

    Args:
        project: 产品根目录。
        target: 单板装用物料上限，省略时使用工程契约。
        quantity: 成品板数，默认五块。
        alternatives: 候选清单，提供时枚举通过技术核验的组合。
        catalog: 基准报价，默认使用产品内的 sourcing.json。
        mode: 选型偏好，默认读取工程或使用均衡型。
        online: 从国内开放平台同批刷新基准和候选，默认使用本地报价。
        provider: 联网时选择商城自购或贴片渠道。
        cache: 可选报价缓存目录。
        max_age_minutes: 启用缓存时允许的报价年龄，零表示强制刷新。
        setup: 每种扩展料整批上料费估值，省略时待询。
        loss_percent: 备料百分比，默认读取工程或采用零。
        self_assembly: 本次试算是否自行装配，默认读取工程条件。
        pcb_spec: 可选的本批国内 PCB 在线计价工艺文件。
        discover: 向立创商城检索主要器件的候选线索，默认关闭。

    Returns:
        基准核算、单板目标差额、询价重点及可选的组合比较结果。

    Raises:
        ValueError: 目标、报价口径、装配条件或候选物料无效。
    """
    source = catalog or project / "sourcing.json"
    if not source.is_file():
        return {"status": "missing", "reason": "缺少采购报价快照。"}
    data = Catalog.model_validate_json(source.read_bytes())
    options = Options.model_validate_json(alternatives.read_bytes()) if alternatives else None
    plan = CostPlan.load(project, data.currency, self_assembly, target)
    if plan.bom_per_board is None:
        return {
            "status": "missing",
            "reason": "请用 --target 或 contracts/cost.json 指定单板物料目标。",
        }
    if mode:
        plan.mode = Mode(mode)
    fee, loss = batch_terms(
        quantity, setup, loss_percent if loss_percent is not None else str(plan.loss_percent)
    )
    sheet = inspect_design(project)["schematic"]
    if not sheet:
        return {"status": "missing", "reason": "需要原生网表核对清单位号。"}
    report: dict[str, Any] = {"target": str(plan.bom_per_board), "mode": plan.mode.value}
    if online:
        if data.currency != "CNY" or data.captured.utcoffset() is None:
            raise ValueError("联网试算需要带时区的人民币报价。")
        if provider == Provider.SMT and plan.self_assembly:
            raise ValueError("自行装配请使用商城自购报价。")
        codes = list(data.offers)
        since = data.captured
        if options:
            if (
                options.currency != data.currency
                or options.captured.utcoffset() is None
                or any(item.offer.supplier != "LCSC" for item in options.candidates.values())
            ):
                raise ValueError("在线比价需要带时区、人民币计价且具有立创编号的候选清单。")
            codes.extend(options.candidates)
            since = max(since, options.captured)
        batch, hit = query_prices(codes, provider, cache, max_age_minutes, since)
        data = online_catalog(data, batch)
        if options:
            for code, item in options.candidates.items():
                item.offer = apply_quote(code, item.offer, batch)
            options.captured = batch.captured
            options.provider = batch.provider
        report.update(cached=hit, traces=batch.traces)
    if pcb_spec:
        report["pcb_quote"] = include_pcb(plan, quantity, pcb_spec)
    if options:
        report.update(
            compare_offers(project, data, options, sheet, quantity, fee, loss, plan, True)
        )
        base = report["baseline"]
    else:
        base = price_batch(data, sheet, quantity, fee, loss, plan=plan)
        report.update(status=base["status"], baseline=base)
    if base.get("mapping_errors"):
        report["reason"] = "请先修复原理图与基准物料映射。"
        return report
    amount = base["bom_per_board"]
    gap = max(Decimal(0), Decimal(amount) - plan.bom_per_board) if amount is not None else None
    report["gap_per_board"] = str(gap) if gap is not None else None
    report["opportunities"] = _opportunities(data, base, gap)
    if discover:
        report["discovery"] = _discover(report["opportunities"])
    return report
