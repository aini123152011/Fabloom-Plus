"""供应商统一报价格式，分开记录自购和贴片渠道。"""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from ...core import Name, StrictModel


class Provider(StrEnum):
    """独立计价的采购渠道。"""

    LCSC = "lcsc"
    SMT = "jlc-smt"

    @property
    def warehouses(self) -> set[str]:
        """返回该渠道报价必须覆盖的全部国内仓库。"""
        return {"gd", "js"} if self == Provider.LCSC else {"smt"}


def warehouse_total(warehouses: dict[str, int | None]) -> int | None:
    """按渠道内的分仓记录汇总库存。

    Args:
        warehouses: 仓库名与可用件数的映射。

    Returns:
        可用件数合计，任一仓库未返回件数时为未知。
    """
    total = 0
    for count in warehouses.values():
        if count is None:
            return None
        total += count
    return total


Price = Annotated[Decimal, Field(gt=0)]
Count = Annotated[int, Field(ge=0, strict=True)]


class PartQuote(StrictModel):
    """按立创编号归集的一份报价。

    Attributes:
        mpn: 制造商型号。
        manufacturer: 供应商给出的品牌名。
        package: 供应商封装说明。
        tiers: 按采购件数下限索引的单价，优先使用折扣价。
        original_tiers: 商城原价，供追溯。
        max_priced_quantity: 有限末档的最大适用件数，默认为无上限。
        warehouses: 各仓可用件数，空值表示未知。
        source: 价格接口的地址。
    """

    mpn: Name
    manufacturer: Name
    package: str | None = None
    tiers: dict[Annotated[int, Field(gt=0)], Price]
    original_tiers: dict[Annotated[int, Field(gt=0)], Price] = {}
    max_priced_quantity: int | None = Field(default=None, gt=0)
    warehouses: dict[Name, Count | None]
    source: Name

    @property
    def stock(self) -> int | None:
        """任一必需仓库缺失时，将可用库存合计保留为未知。"""
        return warehouse_total(self.warehouses)


class QuoteBatch(StrictModel):
    """一次完整查询的可重用记录。

    Attributes:
        provider: 报价渠道。
        captured: 本批查询开始时间，带时区。
        currency: 国内报价币种。
        parts: 以立创编号为键的物料报价。
        traces: 接口路径及相应的服务端追踪编号。
    """

    provider: Provider
    captured: AwareDatetime
    currency: Literal["CNY"] = "CNY"
    parts: dict[Name, PartQuote] = Field(min_length=1)
    traces: list[dict[str, str]]

    @model_validator(mode="after")
    def check_region(self) -> "QuoteBatch":
        """验证报价和库存来自同一采购渠道。

        Returns:
            核验后的查询记录。

        Raises:
            ValueError: 分仓记录与采购渠道不符。
        """
        required = self.provider.warehouses
        if any(set(part.warehouses) != required for part in self.parts.values()):
            raise ValueError("分仓库存与采购渠道不符。")
        for part in self.parts.values():
            if (
                part.max_priced_quantity is not None
                and max(part.tiers, default=0) > part.max_priced_quantity
            ):
                raise ValueError("价格档超出可计价范围。")
        return self
