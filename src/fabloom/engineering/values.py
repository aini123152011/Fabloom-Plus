"""电气预算与仿真共用的元件标称值换算。"""

import math
import re
from decimal import Decimal


def passive_value(
    part: dict, ref: str, kind: str, nets: dict[str, str], expected: set[str]
) -> str | None:
    """按器件类型及实际两端连接取得被动元件标称值。

    Args:
        part: 原生器件属性，兼容原有 KiCad 库符号。
        ref: 原生位号。
        kind: 电阻 R 或电容 C。
        nets: 实际引脚到网络的映射。
        expected: 两个独立端点应连接的网络。

    Returns:
        通过核对的原始标称值，类型、端点或网络不符时为空。
    """
    if part.get("symbol") == f"Device:{kind}":
        ends = [nets.get(f"{ref}.1"), nets.get(f"{ref}.2")]
    elif part.get("passive_kind") == kind:
        ends = [net for pin, net in nets.items() if pin.startswith(f"{ref}.")]
    else:
        return None
    if len(ends) != 2 or len(expected) != 2 or set(ends) != expected:
        return None
    return part.get("value")


_EXPONENTS = {
    "": 0,
    "p": -12,
    "n": -9,
    "u": -6,
    "µ": -6,
    "μ": -6,
    "m": -3,
    "k": 3,
    "K": 3,
    "M": 6,
    "G": 9,
}


def resistance_ohm(text: str) -> Decimal | None:
    """把原理图电阻值换算为欧姆，兼容 SI 前缀和 RKM 小数写法。

    Args:
        text: 原生 Value 字段，如 22R、40k2、4.7 kΩ 或 0R05。

    Returns:
        以 Ω 表示的十进制值，允许零欧姆跳线，无法识别时返回 None。
    """
    value = re.sub(r"\s*(?:Ω|(?i:ohms?))$", "", text.strip())
    rkm = re.fullmatch(r"(\d+)\s*([mRrKkMG])(\d+)", value)
    if rkm:
        return Decimal(f"{rkm[1]}.{rkm[3]}").scaleb(_EXPONENTS.get(rkm[2], 0))
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([pnuµμmkKMG]?)[Rr]?", value)
    if not match:
        return None
    return Decimal(match[1]).scaleb(_EXPONENTS[match[2]])


def nominal(text: str, component: str) -> float:
    """把原理图常用阻容值换算为欧姆或法拉，区分兆与毫。

    Args:
        text: 带可选单位和 SI 前缀的正数。
        component: 原生符号类型 R 或 C。

    Returns:
        以 SI 单位表达的正有限标称值。

    Raises:
        ValueError: 数值、前缀或量纲无效。
    """
    if component == "R":
        parsed = resistance_ohm(text)
        if parsed is None:
            raise ValueError(f"无法识别 {component} 标称值 {text}")
        value = float(parsed)
    else:
        match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([pnuµμmkKMG]?)F?", text.strip())
        if component != "C" or not match:
            raise ValueError(f"无法识别 {component} 标称值 {text}")
        value = float(Decimal(match[1]).scaleb(_EXPONENTS[match[2]]))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"阻容值必须为正有限数 {text}")
    return value
