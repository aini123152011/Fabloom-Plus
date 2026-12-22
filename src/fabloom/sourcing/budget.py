"""按设计用量和实际采购量核算物料、备料、包装余料与预算。"""

from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from ..core import Name, StrictModel, combined_status

Amount = Annotated[Decimal, Field(ge=0)]


class Mode(StrEnum):
    """满足工程约束后采用的选型偏好。"""

    ECONOMY = "economy"
    BALANCED = "balanced"
    PERFORMANCE = "performance"


class ModuleBudget(StrictModel):
    """按位号划分的单板物料预算。

    Attributes:
        refs: 本模块实装位号，跨料号替换时仍按位号归集。
        share_percent: 占单板目标的百分比，未分配份额留给其他物料。
    """

    refs: list[Name] = Field(min_length=1)
    share_percent: Decimal = Field(gt=0, le=100)


class BatchBudget(StrictModel):
    """指定板数下的采购目标和其他整批报价。

    Attributes:
        limit: 本批支出上限，省略时只核算费用。
        extras: 本批另计的具名费用，例如裸板、贴装加工和运费，空值表示待询。
    """

    limit: Amount | None = None
    extras: dict[Name, Amount | None] = {}


class CostPlan(StrictModel):
    """独立于供应商报价快照的产品成本目标。

    Attributes:
        currency: 与采购快照一致的三字母币种。
        bom_per_board: 每板实际装用的物料金额上限，按本批采购价计算。
        self_assembly: 自行装配时免计贴片厂上料费，默认按贴装报价核算。
        loss_percent: 按料号向上取整的备料百分比，默认零。
        batches: 按成品板数指定整批预算及额外费用，仅对相同数量生效。
        modules: 按模块指定实装位号与单板目标份额，省略时只检查整板。
        mode: 选型偏好，默认均衡型。
        premium_percent: 均衡型允许高于最低合格整批费用的百分比，默认 5。
    """

    currency: str = Field(pattern=r"^[A-Z]{3}$")
    bom_per_board: Amount | None = None
    self_assembly: bool = Field(default=False, strict=True)
    loss_percent: Decimal = Field(default=Decimal(0), ge=0, le=100)
    batches: dict[Annotated[int, Field(gt=0)], BatchBudget] = {}
    modules: dict[Name, ModuleBudget] = {}
    mode: Mode = Mode.BALANCED
    premium_percent: Decimal = Field(default=Decimal(5), ge=0, le=100)

    @classmethod
    def load(
        cls,
        project: Path,
        currency: str,
        self_assembly: bool | None = None,
        bom_budget: str | None = None,
    ) -> "CostPlan":
        """读取产品约束并应用仅本次命令生效的试算条件。

        Args:
            project: 产品目录。
            currency: 采购报价币种。
            self_assembly: 本次试算是否自行装配，省略时采用工程约束。
            bom_budget: 临时单板装用物料上限，缺省采用工程约束。

        Returns:
            本轮基准与所有候选共用的成本条件。

        Raises:
            ValueError: 目标格式无效或币种与报价不一致。
        """
        path = project / "contracts/cost.json"
        plan = (
            cls.model_validate_json(path.read_text(encoding="utf-8-sig"))
            if path.is_file()
            else cls(currency=currency)
        )
        if plan.currency != currency:
            raise ValueError("成本目标和采购快照的币种须一致。")
        if self_assembly is not None:
            plan.self_assembly = self_assembly
        if bom_budget is not None:
            plan = cls.model_validate({**plan.model_dump(), "bom_per_board": bom_budget})
        return plan


def material_breakdown(result: dict[str, Any]) -> None:
    """依照实际选中的价格档拆分物料支出，按单板装用金额列出主要器件。

    Args:
        result: 已按订货编号合并位号和包装的计价结果，原地补充数量及金额。
    """
    quantity = result["quantity"]
    bom = reserve = surplus = Decimal(0)
    priced = []
    for line in result["lines"]:
        count = len(line["refs"])
        fitted = count * quantity
        line["fitted"] = fitted
        line["reserve"] = line["required"] - fitted
        line["surplus"] = line["buy"] - line["required"]
        if line["unit"] is None:
            continue
        unit = Decimal(line["unit"])
        per_board = count * unit
        bom += per_board
        reserve += unit * line["reserve"]
        surplus += unit * line["surplus"]
        priced.append((per_board, line))
    complete = len(priced) == len(result["lines"]) and not result.get("mapping_errors")
    result["known_bom_per_board"] = str(bom)
    result["bom_per_board"] = str(bom) if complete else None
    result["known_reserve"] = str(reserve)
    result["known_surplus"] = str(surplus)
    priced.sort(key=lambda item: (-item[0], item[1]["code"]))
    result["drivers"] = [
        {
            "code": line["code"],
            "mpn": line["mpn"],
            "refs": line["refs"],
            "bom_per_board": str(amount),
            "share_percent": str((amount * 100 / bom).quantize(Decimal("0.01")))
            if complete and bom
            else None,
        }
        for amount, line in priced[:5]
    ]


def check_budget(result: dict[str, Any], plan: CostPlan, batch: BatchBudget) -> None:
    """按未舍入金额比较目标，缺价时仅能由已知小计判定超支。

    Args:
        result: 含物料拆分和整批费用的结果，原地记录预算判定与差额。
        plan: 本次采用的成本目标。
        batch: 当前板数对应的整批目标。
    """
    budget = {}
    states = {result["status"]}
    total = Decimal(result["known_total"])
    bom = Decimal(result["known_bom_per_board"])
    limits = [
        (
            "bom_per_board",
            "单板装用物料",
            plan.bom_per_board,
            bom,
            result["bom_per_board"] is not None,
        ),
        ("batch_total", "整批采购", batch.limit, total, result["total"] is not None),
    ]
    if plan.modules:
        if plan.bom_per_board is None or sum(m.share_percent for m in plan.modules.values()) > 100:
            raise ValueError("模块预算需要单板物料目标，分配比例合计须在 100% 以内。")
        units = {ref: line["unit"] for line in result["lines"] for ref in line["refs"]}
        assigned: set[str] = set()
        for name, module in plan.modules.items():
            refs = set(module.refs)
            if len(refs) != len(module.refs) or assigned & refs or refs - units.keys():
                raise ValueError(f"模块 {name} 的位号重复或未包含在采购清单中。")
            assigned.update(refs)
            amount = sum((Decimal(units[ref] or 0) for ref in refs), Decimal(0))
            module_limit = plan.bom_per_board * module.share_percent / 100
            complete = all(units[ref] is not None for ref in refs) and not result.get(
                "mapping_errors"
            )
            limits.append((f"module:{name}", f"模块 {name}", module_limit, amount, complete))
    for key, label, limit, amount, complete in limits:
        if limit is None:
            continue
        remaining = limit - amount
        status = "pass" if complete else "missing"
        if remaining < 0 and not result.get("mapping_errors"):
            status = "fail"
            result["issues"].append(f"{label}已知金额超出预算 {-remaining} {plan.currency}。")
        states.add(status)
        budget[key] = {
            "status": status,
            "limit": str(limit),
            **({"known_amount": str(amount)} if key.startswith("module:") else {}),
            "remaining": str(remaining) if complete or status == "fail" else None,
        }
    if budget:
        result["budget"] = budget
        result["status"] = combined_status(states)
