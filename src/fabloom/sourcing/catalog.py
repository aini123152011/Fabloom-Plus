"""接收供应商物料清单和可追溯的报价快照。"""

import os
import re
import tempfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

import typer
from pydantic import Field, field_validator, model_validator

from ..core import Name, StrictModel
from ..core.storage import write_json
from .cache import query_prices
from .providers import Count, Provider, QuoteBatch
from .providers.base import warehouse_total


class Offer(StrictModel):
    """同一订货编号只计算一次上料费，阶梯单价以采购件数为键。

    Attributes:
        mpn: 厂商订货型号。
        manufacturer: 生产厂商，区分同名料号。
        resistance_ohm: 供应商规格中的标称阻值，单位 Ω。留空沿用原清单核验方式。
        supplier: 报价方，默认使用原生采购清单的 LCSC。
        refs: 选用该料的全部位号，备选料留空。
        stock: 查询时可用件数，空值表示待询。
        library: 贴装库类别。
        tiers: 起始数量到单价的映射，空表表示缺价。
        original_tiers: 商城折扣前的单价，按采购数量下限索引。
        warehouses: 本次查询的各仓可用库存，未分仓时为空表。
        max_priced_quantity: 有限末档的最大适用数量，省略时无上限。
        moq: 最少采购数量，单位为件。
        multiple: 包装或下单数量倍数，单位为件。
        setup: 本批次该料号一次性费用，未知时采用批次设定。
        verified: 引脚、封装和电气规格是否经设计人员核对。
        source: 可追溯的供应商或手册链接。
    """

    mpn: Name
    manufacturer: Name
    resistance_ohm: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    supplier: Name = "LCSC"
    refs: list[Name]
    stock: int | None = Field(default=None, ge=0)
    library: Literal["basic", "extended", "other"] = "other"
    tiers: dict[int, Decimal] = {}
    original_tiers: dict[int, Decimal] = {}
    warehouses: dict[Name, Count | None] = {}
    max_priced_quantity: int | None = Field(default=None, gt=0)
    moq: int = Field(default=1, ge=1)
    multiple: int = Field(default=1, ge=1)
    setup: Decimal | None = Field(default=None, ge=0)
    verified: bool = False
    source: Name

    @field_validator("stock", mode="before")
    @classmethod
    def validate_stock(cls, value: object) -> object:
        """拒绝把布尔库存误读为零件数，兼容旧清单中的数字字符串。

        Args:
            value: 供应商库存原值，缺货为零，未知为 None。

        Returns:
            交给整数字段继续校验的输入值。

        Raises:
            ValueError: 库存是布尔标志。
        """
        if isinstance(value, bool):
            raise ValueError("库存应为件数或空值。")
        return value

    @model_validator(mode="after")
    def validate_prices(self) -> "Offer":
        """排除无效价格档。

        Returns:
            通过校验的物料。

        Raises:
            ValueError: 阶梯起点或价格非正。
        """
        if any(
            q < 1 or p <= 0 for table in (self.tiers, self.original_tiers) for q, p in table.items()
        ):
            raise ValueError("阶梯数量和单价必须大于零")
        if (
            self.max_priced_quantity is not None
            and max(self.tiers, default=0) > self.max_priced_quantity
        ):
            raise ValueError("末档起点超出可计价数量。")
        if self.warehouses and self.stock != warehouse_total(self.warehouses):
            raise ValueError("可用库存与分仓合计不符。")
        return self

    def purchase_quantity(self, needed: int) -> int:
        """按起订量和下单倍数计算最少可购件数。

        Args:
            needed: 含备料的需求件数或待核对的价格档起点。

        Returns:
            向上取整后实际下单的件数。
        """
        return ((max(needed, self.moq) + self.multiple - 1) // self.multiple) * self.multiple

    def price_at(self, quantity: int) -> tuple[int | None, Decimal | None]:
        """按实际采购数量选择覆盖该件数的阶梯价。

        Args:
            quantity: 已完成起订量和包装取整的件数。

        Returns:
            适用的阶梯下限和单价，超出报价范围时均为空。
        """
        if self.max_priced_quantity is not None and quantity > self.max_priced_quantity:
            return None, None
        tier = max((start for start in self.tiers if start <= quantity), default=None)
        return (tier, self.tiers[tier]) if tier is not None else (None, None)


class Catalog(StrictModel):
    """一次报价的计价依据和物料覆盖范围。

    Attributes:
        captured: 报价采集时间。
        currency: 全表使用的单一币种。
        assumptions: 价格档、包装和费用的适用条件。
        offers: 供应商编号到报价的映射。
        excluded: 免采购的位号及原因。
        provider: 线上报价渠道，旧版离线报价可省略。
        traces: 嘉立创接口路径及追踪编号。
    """

    captured: datetime
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    assumptions: Name
    offers: dict[Name, Offer]
    excluded: dict[Name, Name] = {}
    provider: Provider | None = None
    traces: list[dict[str, str]] = []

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
        if self.provider is not None:
            required = self.provider.warehouses
            if self.currency != "CNY" or any(
                set(item.warehouses) != required for item in self.offers.values()
            ):
                raise ValueError("嘉立创国内报价的币种或分仓信息不符。")
        return self


def apply_quote(code: str, original: Offer, batch: QuoteBatch) -> Offer:
    """核对商品身份并仅更新本次接口提供的字段。

    Args:
        code: 原清单的立创编号。
        original: 工程确认过的原始采购条件或候选料。
        batch: 本轮查询结果。

    Returns:
        保留工程位号及包装约定的独立物料报价。

    Raises:
        ValueError: 供应商、厂商或型号与原物料不符。
    """
    part = batch.parts[code]
    # 官方品牌可能在英文名称后附中文名，仅接受完整名称或原有英文名的精确匹配。
    brand = part.manufacturer.casefold()
    short = re.sub(r"\s*[(（][\u4e00-\u9fff]+[)）]$", "", brand)
    if (
        original.supplier != "LCSC"
        or part.mpn != original.mpn
        or original.manufacturer.casefold() not in {brand, short}
    ):
        raise ValueError(f"{code} 的供应商、厂商或型号与原清单不符。")
    # 整卷封装数量与可拆零采购倍数含义不同，沿用工程确认的包装、库别和上料费。
    return original.model_copy(
        update={
            "stock": part.stock,
            "tiers": part.tiers,
            "original_tiers": part.original_tiers,
            "warehouses": part.warehouses,
            "max_priced_quantity": part.max_priced_quantity,
            "source": part.source,
        }
    )


def online_catalog(catalog: Catalog, batch: QuoteBatch) -> Catalog:
    """用同一轮嘉立创报价替换工程中所有物料的价格和库存。

    Args:
        catalog: 原始工程清单。
        batch: 覆盖原清单的线上报价。

    Returns:
        可单独复核的人民币报价快照。

    Raises:
        ValueError: 报价时间、币种或清单不匹配。
    """
    if (
        catalog.currency != batch.currency
        or catalog.captured.utcoffset() is None
        or batch.captured < catalog.captured
    ):
        raise ValueError("请核对原清单币种、时区及新报价采集时间。")
    offers = {code: apply_quote(code, offer, batch) for code, offer in catalog.offers.items()}
    return Catalog(
        captured=batch.captured,
        currency=batch.currency,
        provider=batch.provider,
        traces=batch.traces,
        offers=offers,
        excluded=catalog.excluded,
        assumptions=f"嘉立创国内开放平台 {batch.provider.value} 人民币阶梯价及可用库存。起订量、包装倍数、贴装库别及上料费沿用工程清单。",
    )


def refresh_catalogs(catalogs: dict[str, Catalog], provider: Provider) -> dict[str, Catalog]:
    """按立创编号合并多份方案清单为一轮国内询价。

    Args:
        catalogs: 各技术路线或模块组合的采购快照。
        provider: 统一的商城或贴片报价渠道。

    Returns:
        同次询价更新后的独立清单。

    Raises:
        ValueError: 缺少可询价的人民币清单或物料身份不符。
    """
    codes = sorted({code for data in catalogs.values() for code in data.offers})
    if not codes or any(data.currency != "CNY" for data in catalogs.values()):
        raise ValueError("在线询价需要至少一份含立创编号的人民币候选清单。")
    quotes, _ = query_prices(codes, provider, None, 0)
    return {key: online_catalog(data, quotes) for key, data in catalogs.items()}


def refresh_prices(
    project: Path,
    output: Annotated[Path | None, typer.Argument()] = None,
    quotes: Path | None = None,
    online: bool = False,
    provider: Provider = Provider.LCSC,
    cache: Path | None = None,
    max_age_minutes: int = 15,
) -> dict:
    """用 --online 查询嘉立创国内报价，或用 --quotes 导入本地报价，独占生成新快照。

    Args:
        project: 含 sourcing.json 的产品目录。
        output: 尚不存在的报价快照路径，默认写到工程 quotes 目录。
        quotes: 按采购清单格式整理的官方报价，省略时提示采集方式。
        online: 为真时按清单逐项调用国内开放平台。
        provider: 默认查询商城自购，jlc-smt 查询贴片厂。
        cache: 可选报价缓存目录。
        max_age_minutes: 缓存有效分钟数，默认 15，零表示强制刷新。

    Returns:
        新报价的路径和更新的料号数量，或缺失输入的提示。

    Raises:
        ValueError: 币种、时间、料号、厂商或型号不符，或报价数据无效。
        FileExistsError: 目标路径已有报价文件。
    """
    source = project / "sourcing.json"
    before = source.read_bytes()
    catalog = Catalog.model_validate_json(before)
    if online and quotes is not None:
        raise ValueError("--online 与 --quotes 仅可选用一种报价来源。")
    if not online and quotes is None:
        return {
            "status": "missing",
            "reason": "请用 --online 查询嘉立创国内报价，或用 --quotes 指定本地报价清单。",
        }
    if output is not None and output.exists():
        raise FileExistsError(f"目标快照已存在 {output}")
    hit = False
    if quotes is not None:
        latest = Catalog.model_validate_json(quotes.read_bytes())
    else:
        if catalog.currency != "CNY":
            raise ValueError("国内开放平台使用人民币，请核对清单币种 CNY。")
        batch, hit = query_prices(
            list(catalog.offers), provider, cache, max_age_minutes, catalog.captured
        )
        latest = online_catalog(catalog, batch)
    if latest.currency != catalog.currency:
        raise ValueError("新报价与原清单的币种不同。")
    if latest.captured.utcoffset() is None or catalog.captured.utcoffset() is None:
        raise ValueError("请为两份报价的采集时间注明时区。")
    if latest.captured < catalog.captured:
        raise ValueError("新报价采集时间早于原清单。")
    if not catalog.offers or latest.offers.keys() != catalog.offers.keys():
        raise ValueError("新报价须完整覆盖原清单的料号且无额外料号。")
    for code, original in catalog.offers.items():
        offer = latest.offers[code]
        if (offer.mpn, offer.manufacturer) != (original.mpn, original.manufacturer):
            raise ValueError(f"{code} 的厂商或型号与原清单不符。")
        # 位号和工程确认状态只取自产品基线。未知库存和缺失价格档保留空值。
        if original.resistance_ohm is not None:
            if offer.resistance_ohm not in (None, original.resistance_ohm):
                raise ValueError(f"{code} 的标称阻值与原清单不符。")
            offer.resistance_ohm = original.resistance_ohm
        catalog.offers[code] = offer.model_copy(
            update={"refs": original.refs, "verified": original.verified}
        )
    catalog.captured = latest.captured
    catalog.assumptions = latest.assumptions
    catalog.provider = latest.provider
    catalog.traces = latest.traces
    if output is None:
        stamp = latest.captured.strftime("%Y%m%dT%H%M%S%f%z")
        output = project / "quotes" / f"{latest.provider or 'local'}-{stamp}-{uuid4().hex[:8]}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as stage:
        temp = Path(stage) / "quotes.json"
        write_json(temp, catalog.model_dump(mode="json"))
        if source.read_bytes() != before:
            raise ValueError("询价期间原始清单发生变化，请重新查询。")
        os.link(temp, output)
    result = {"path": str(output.resolve()), "updated": len(catalog.offers)}
    if online:
        missing = [
            f"{code} {label}"
            for code, item in catalog.offers.items()
            for label, unknown in (("库存", item.stock is None), ("单价", not item.tiers))
            if unknown
        ]
        result.update(
            status="missing" if missing else "pass",
            provider=provider,
            captured=catalog.captured.isoformat(),
            cached=hit,
            missing=missing,
        )
    return result
