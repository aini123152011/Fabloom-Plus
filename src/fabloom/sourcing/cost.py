"""按唯一料号、批量和包装条件核算采购成本。"""

from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Any

from ..core import combined_status
from ..project import inspect_design
from .budget import BatchBudget, CostPlan, check_budget, material_breakdown
from .catalog import Catalog
from .mapping import check_mapping
from .providers import Provider, pcb_price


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


def include_pcb(plan: CostPlan, quantity: int, spec: Path) -> dict:
    """将国内裸板在线支付总额计入相同批量的本次试算。

    Args:
        plan: 本轮独立成本契约，原地补充裸板费用。
        quantity: 计价板数。
        spec: 嘉立创在线制板工艺请求文件。

    Returns:
        含工艺、明细及追踪编号的原始计价报告。

    Raises:
        ValueError: 币种、板数不符或已有重复的整批费用。
    """
    batch = plan.batches.setdefault(quantity, BatchBudget())
    if plan.currency != "CNY" or batch.extras.get("pcb") is not None:
        raise ValueError("PCB 在线试算需要 CNY 币种，并将相应批量的 extras.pcb 留空。")
    quote = pcb_price(spec)
    if quote["quantity"] != quantity:
        raise ValueError("PCB 计价板数与采购批量不一致。")
    if quote["charges"].get("expressMoney") and batch.extras.get("shipping"):
        raise ValueError("PCB 支付总额含运费，请核对 extras.shipping，避免重复计费。")
    batch.extras["pcb"] = Decimal(quote["total"]) if quote["total"] is not None else None
    return quote


def _cost_changes(previous: dict, current: dict) -> dict:
    """按相同板数比较两版工程，列出导致整批支出变化的物料与附加费用。

    Args:
        previous: 旧工程按当时的网表、报价和成本约束复算的结果。
        current: 当前工程的单批核算结果。

    Returns:
        金额增量及物料、备料、费用的前后值，缺项时保留待询。

    Raises:
        ValueError: 工程缺少核算依据或报价币种不一致。
    """
    if "lines" not in previous or previous.get("mapping_errors") or current.get("mapping_errors"):
        raise ValueError("请核对两版原生网表与采购清单后再比较成本。")
    if previous["currency"] != current["currency"]:
        raise ValueError("改版前后的报价币种须一致。")
    before = {line["code"]: line for line in previous["lines"]}
    after = {line["code"]: line for line in current["lines"]}
    changes = {}
    for code in sorted(before.keys() | after.keys()):
        old, new = before.get(code, {}), after.get(code, {})
        fields = (
            "refs",
            "mpn",
            "required",
            "buy",
            "tier",
            "unit",
            "materials",
            "setup",
            "shortage",
        )
        detail = {
            key: {"before": old.get(key), "after": new.get(key)}
            for key in fields
            if old.get(key) != new.get(key)
        }
        if detail:
            changes[code] = detail
    delta = None
    if previous["total"] is not None and current["total"] is not None:
        delta = str(Decimal(current["total"]) - Decimal(previous["total"]))
    return {
        "status": "pass" if delta is not None else "missing",
        "previous_captured": previous["captured"],
        "total_delta": delta,
        "previous_missing": previous["missing"],
        "previous_issues": previous["issues"],
        "lines": changes,
        "conditions": {
            key: {"before": previous.get(key), "after": current.get(key)}
            for key in ("provider", "self_assembly", "loss_percent", "extras")
            if previous.get(key) != current.get(key)
        },
    }


def estimate_cost(
    project: Path,
    quantity: int = 5,
    setup: str | None = None,
    catalog: Path | None = None,
    loss_percent: str | None = None,
    self_assembly: bool | None = None,
    bom_budget: str | None = None,
    also: list[int] | None = None,
    pcb_spec: Path | None = None,
    previous: Path | None = None,
) -> dict[str, Any]:
    """核对单板装用物料、备料、包装余料与整批预算，用 --also 追加对比批量。

    Args:
        project: 产品根目录。
        quantity: 本批成品板数量。
        setup: 每种扩展料的一次性费用估值，默认待询。
        catalog: 可选报价快照，默认使用产品内的 sourcing.json。
        loss_percent: 各料号备料百分比，默认采用工程约束或零。
        self_assembly: 自行装配免计逐料上料费，省略时采用工程约束。
        bom_budget: 本次试算的单板装用物料上限，默认读取工程成本目标。
        also: 附加对比板数，每批分别下单，共用本轮网表与报价。
        pcb_spec: 本批裸板在线计价工艺文件，省略时采用工程中保存的费用。
        previous: 旧版工程目录，提供时以相同板数复算并比较两版成本。

    Returns:
        逐料采购件数、缺货量、单板费用和缺失证据。报价缺项时仅提供已知小计。

    Raises:
        ValueError: 板数、费用、位号或报价配置无效。
    """
    source = catalog or project / "sourcing.json"
    if not source.is_file():
        return {"status": "missing", "reason": "缺少采购报价快照。"}
    data = Catalog.model_validate_json(source.read_bytes())
    plan = CostPlan.load(project, data.currency, self_assembly, bom_budget)
    setup_fee, loss = batch_terms(
        quantity, setup, loss_percent if loss_percent is not None else str(plan.loss_percent)
    )
    sheet = inspect_design(project)["schematic"]
    if not sheet:
        return {"status": "missing", "reason": "需要原生网表核对清单位号。"}
    if not also:
        pcb = include_pcb(plan, quantity, pcb_spec) if pcb_spec else None
        result = price_batch(data, sheet, quantity, setup_fee, loss, plan=plan)
        if pcb:
            result["pcb_quote"] = pcb
        if previous:
            old = estimate_cost(
                previous, quantity, setup, loss_percent=loss_percent, self_assembly=self_assembly
            )
            changes = _cost_changes(old, result)
            result["changes"] = changes
            result["status"] = combined_status({result["status"], changes["status"]})
        return result
    if pcb_spec or previous:
        raise ValueError("PCB 询价或改版对比仅对应一批板数，请分别核算。")
    batches = []
    for count in dict.fromkeys([quantity, *also]):
        result = price_batch(data, sheet, count, setup_fee, loss, plan=plan)
        # 对比只展开主要器件，单批查询保留全部采购明细。
        del result["lines"]
        batches.append(result)
    return {
        "status": combined_status({batch["status"] for batch in batches}),
        "currency": data.currency,
        "captured": data.captured.isoformat(),
        "batches": batches,
    }


def release_cost(project: Path, data: Catalog, sheet: dict, quantity: int) -> dict[str, Any]:
    """按工程中保存的装配、备料和预算条件计算或复验制造清单。

    Args:
        project: 产品根目录，未声明成本契约的工程沿用原制造清单格式。
        data: 与制造包同版的采购报价。
        sheet: 本次回读的原生网表。
        quantity: 制造批量，单位为块。

    Returns:
        可逐项复核的制造成本明细。

    Raises:
        ValueError: 批量、报价或成本契约无效。
    """
    if not (project / "contracts/cost.json").is_file():
        return price_batch(data, sheet, quantity, None)
    plan = CostPlan.load(project, data.currency)
    return price_batch(
        data, sheet, quantity, None, plan.loss_percent, plan=plan, quote_details=False
    )


def price_batch(
    data: Catalog,
    sheet: dict | None,
    quantity: int,
    setup_fee: Decimal | None,
    loss_percent: Decimal = Decimal(0),
    supplier_fees: dict[str, Decimal | None] | None = None,
    plan: CostPlan | None = None,
    quote_details: bool = True,
) -> dict[str, Any]:
    """按已解析的清单与对应设计逐料计费。

    Args:
        data: 同一币种与采集时点的清单。
        sheet: 原生网表或已核准替代方案的物料映射。仅在方案预估时传入空值。
        quantity: 本批板数。
        setup_fee: 每种扩展料本批上料费估值，缺省表示待询。
        loss_percent: 在执行 MOQ 和包装取整前额外备料的百分比，默认零。
        supplier_fees: 比价时按实际使用的供应商收取一次的费用，空值表示待询。
        plan: 报告采用的成本条件，省略时兼容既有制造包的计价格式。
        quote_details: 为假时保留旧版离线制造包的逐料字段，线上报价始终保留追溯信息。

    Returns:
        每个订货编号的采购量、库存缺口、阶梯价和整板成本。

    Raises:
        ValueError: 批量、装配方式、币种或清单位号无效。
    """
    if type(quantity) is not int or quantity < 1:
        raise ValueError("批量须为正整数。")
    if plan and plan.currency != data.currency:
        raise ValueError("成本目标和采购快照的币种须一致。")
    if plan and plan.self_assembly and setup_fee is not None:
        raise ValueError("自行装配与扩展料上料费假设不能同时指定。")
    if plan and plan.self_assembly and data.provider == Provider.SMT:
        raise ValueError("自行装配请使用立创商城自购报价，当前快照来自 SMT 贴片库。")
    mapping = check_mapping(data, sheet["components"] if sheet is not None else None)
    missing = [item.message for item in mapping if item.status == "missing"]
    issues = [item.message for item in mapping if item.status == "fail"]
    lines: list[dict[str, Any]] = []
    materials = fees = Decimal(0)
    for code, offer in data.offers.items():
        if not offer.refs:
            continue
        if not offer.verified:
            missing.append(f"{code} 电气和封装核验")
        needed = int(
            (quantity * len(offer.refs) * (1 + loss_percent / 100)).to_integral_value(
                rounding=ROUND_CEILING
            )
        )
        buy = offer.purchase_quantity(needed)
        tier, price = offer.price_at(buy)
        fee = Decimal(0) if plan and plan.self_assembly else offer.setup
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
        if (plan is not None and quote_details) or data.provider:
            lines[-1].update(
                tier=tier,
                stock=offer.stock,
                source=offer.source,
                warehouses=offer.warehouses,
                library=offer.library,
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
    batch = (plan.batches.get(quantity) if plan else None) or BatchBudget()
    extras = Decimal(0)
    for name, amount in batch.extras.items():
        if amount is None:
            missing.append(f"{name} 整批费用")
        else:
            extras += amount
    total = materials + fees + order_total + extras
    per_board = str((total / quantity).quantize(Decimal("0.0001")))
    if sheet is None and not lines:
        raise ValueError("方案采购清单至少需要一个有位号的报价物料。")
    result: dict[str, Any] = {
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
        **({"mapping_errors": [item.message for item in mapping]} if mapping else {}),
        "issues": issues,
        "missing": missing,
        "lines": lines,
    }
    if data.provider:
        result["provider"] = data.provider.value
    if sheet is None:
        result["basis"] = "proposal_catalog"
        result["native_verified"] = False
    if plan is not None:
        result.update(
            self_assembly=plan.self_assembly,
            loss_percent=str(loss_percent),
            extras=batch.model_dump(mode="json")["extras"],
            known_extras=str(extras),
            known_total=str(total),
            total=str(total) if result["status"] == "pass" else None,
        )
        material_breakdown(result)
        check_budget(result, plan, batch)
    return result
