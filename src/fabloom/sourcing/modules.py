"""从来源工程截取模块清单，按实例位号合并同批采购条件。"""

from datetime import datetime

from ..models.schematic import Drawing
from .catalog import Catalog, Offer
from .mapping import check_mapping


def module_catalog(source: Catalog, drawing: Drawing) -> Catalog:
    """提取模块内的报价，复用整板核算的位号、阻值和订货身份检查。

    Args:
        source: 来源工程的采购清单。
        drawing: 模块绘图计划，位号与来源工程一致。

    Returns:
        只含本模块实体位号的报价快照，库存和单价可待询。

    Raises:
        ValueError: 时间缺少时区、位号与料号不符或没有可采购项。
    """
    if source.captured.utcoffset() is None:
        raise ValueError("模块报价请注明采集时区。")
    parts = {
        part.reference: {"value": part.value, **{k.lower(): v for k, v in part.properties.items()}}
        for part in drawing.parts
        if not part.reference.startswith("#")
    }
    offers = {}
    for code, item in source.offers.items():
        refs = [ref for ref in item.refs if ref in parts]
        if refs:
            offers[code] = item.model_copy(update={"refs": refs})
    excluded = {ref: reason for ref, reason in source.excluded.items() if ref in parts}
    if not offers or any(parts[ref].get("lcsc") for ref in excluded):
        raise ValueError("模块须包含可采购物料，免采购位号请移除立创编号。")
    result = source.model_copy(update={"offers": offers, "excluded": excluded})
    errors = check_mapping(result, parts)
    if errors:
        raise ValueError(f"模块清单与绘图计划不符 {[item.message for item in errors]}")
    return result


def merge_catalogs(items: list[tuple[Catalog, dict[str, str]]]) -> Catalog:
    """合并已展开的实例清单，同一料号按最近一次报价计价且只使用一份库存。

    Args:
        items: 每个实例的快照及完整位号映射，至少一项。

    Returns:
        交给统一批量核算或国内询价的整板清单。

    Raises:
        ValueError: 采购渠道、币种、料号身份、包装条件或同一时点报价冲突。
    """
    first = items[0][0]
    offers: dict[str, Offer] = {}
    times: dict[str, datetime] = {}
    excluded = {}
    traces = []
    terms = {"manufacturer", "mpn", "resistance_ohm", "library", "setup", "moq", "multiple"}
    for data, mapping in items:
        if (data.currency, data.provider) != (first.currency, first.provider):
            raise ValueError("组合模块的报价币种和采购渠道须一致。")
        excluded.update({mapping[ref]: reason for ref, reason in data.excluded.items()})
        for trace in data.traces:
            if trace not in traces:
                traces.append(trace)
        for code, item in data.offers.items():
            refs = [mapping[ref] for ref in item.refs]
            previous = offers.get(code)
            chosen = item
            if previous is not None:
                if previous.model_dump(include=terms) != item.model_dump(include=terms):
                    raise ValueError(f"{code} 的订货身份或采购条件冲突。")
                ignored = {"refs", "source", "verified"}
                if times[code] == data.captured and previous.model_dump(
                    exclude=ignored
                ) != item.model_dump(exclude=ignored):
                    raise ValueError(f"{code} 的同一时点报价冲突。")
                if times[code] > data.captured:
                    chosen = previous
                refs = previous.refs + refs
            verified = item.verified and (previous is None or previous.verified)
            offers[code] = chosen.model_copy(update={"refs": refs, "verified": verified})
            times[code] = max(data.captured, times.get(code, data.captured))
    return Catalog(
        currency=first.currency,
        captured=max(times.values()),
        assumptions="模块参考快照，同料号按最近一次报价合并。各料采集时间 "
        + ", ".join(f"{code} {time.isoformat()}" for code, time in times.items()),
        offers=offers,
        excluded=excluded,
        provider=first.provider,
        traces=traces,
    )
