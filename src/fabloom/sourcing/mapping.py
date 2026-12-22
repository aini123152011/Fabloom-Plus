"""核对采购位号、订货身份与原理图阻值，独立于价格和批量。"""

from typing import Literal, NamedTuple

from ..engineering.values import resistance_ohm
from .catalog import Catalog


class MappingIssue(NamedTuple):
    """采购清单与设计之间的一项差异。

    Attributes:
        status: 缺少证据为 missing，已知冲突为 fail。
        message: 含位号或料号的诊断说明。
    """

    status: Literal["missing", "fail"]
    message: str


def check_mapping(data: Catalog, components: dict | None) -> list[MappingIssue]:
    """逐项核实采购清单与设计的双向覆盖及订货身份。

    Args:
        data: 含订购项和免采购位号的清单。
        components: 原生网表或绘图计划的位号映射，方案预估时为空值。

    Returns:
        按清单顺序排列的缺证和冲突诊断。

    Raises:
        ValueError: 一个实体位号分配了多个采购或免采购条件。
    """
    refs = set(data.excluded)
    errors: list[MappingIssue] = []
    for code, offer in data.offers.items():
        expected = {"mpn": offer.mpn, "manufacturer": offer.manufacturer}
        if offer.supplier == "LCSC":
            expected["lcsc"] = code
        for ref in offer.refs:
            if ref in refs:
                raise ValueError(f"重复计算位号 {ref}")
            refs.add(ref)
            if components is None:
                continue
            part = components.get(ref, {})
            if absent := expected.keys() - part.keys():
                errors.append(MappingIssue("missing", f"{ref} 缺少原生字段 {sorted(absent)}"))
            if any(part[k] != expected[k] for k in expected.keys() & part.keys()):
                errors.append(MappingIssue("fail", f"{ref} 的原生料号与 {code} 不符"))
            if offer.resistance_ohm is None:
                continue
            value = part.get("value") or ""
            resistance = resistance_ohm(value)
            if resistance is None:
                errors.append(
                    MappingIssue("missing", f"{ref} 缺少可解析的原理图阻值，当前为 {value!r}")
                )
            elif resistance != offer.resistance_ohm:
                errors.append(
                    MappingIssue(
                        "fail", f"{ref} 的 {value} 与 {code} 标称 {offer.resistance_ohm} Ω 不符"
                    )
                )
    if components is not None:
        actual = set(components)
        if refs - actual:
            errors.append(MappingIssue("fail", f"清单含多余位号 {sorted(refs - actual)}"))
        if actual - refs:
            errors.append(MappingIssue("missing", f"缺少报价位号 {sorted(actual - refs)}"))
    return errors
