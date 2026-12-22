"""按组合后的物理网络检查模块端口，汇总输入端的真实负载。"""

from decimal import Decimal
from typing import Literal, Self

from pydantic import model_validator

from ..core import Name, StrictModel
from .feasibility import Demand, Positive


class Port(StrictModel):
    """一个模块网络对外提供的电气接口。

    Attributes:
        kind: power 为供电，ground 为参考地，其余为精确匹配的信号类型。
        direction: in 为负载，out 为驱动，io 为双向，passive 仅用于地。
        voltage_v: 输出保证范围或输入容许范围，单位 V，地省略。
        peak_ma: 电源输出能力或输入端最坏工况总需求，单位 mA。
        average_ma: 可选的电源输入平均电流，单位 mA。
    """

    kind: Name
    direction: Literal["in", "out", "io", "passive"]
    voltage_v: tuple[Positive, Positive] | None = None
    peak_ma: Positive | None = None
    average_ma: Positive | None = None

    @model_validator(mode="after")
    def validate_port(self) -> Self:
        """检查方向和电气参数的含义。

        Returns:
            各边界一致的接口。

        Raises:
            ValueError: 类型与方向不符、电压倒置或电流无效。
        """
        if self.kind == "ground":
            if self.direction != "passive" or self.voltage_v:
                raise ValueError("地端口应使用 passive 并省略电压。")
        elif (
            self.direction == "passive"
            or not self.voltage_v
            or self.voltage_v[0] > self.voltage_v[1]
        ):
            raise ValueError("请声明有效的信号方向和有序电压范围。")
        if self.kind == "power":
            if self.direction not in {"in", "out"} or self.peak_ma is None:
                raise ValueError("电源端口需要 in 或 out 和峰值电流。")
            if self.average_ma and (self.direction != "in" or self.average_ma > self.peak_ma):
                raise ValueError("平均电流仅适用于电源输入且不能超过峰值。")
        elif self.peak_ma or self.average_ma:
            raise ValueError("电流预算仅适用于电源端口。")
        return self


def _common_voltage(ports: list[Port]) -> tuple[Decimal, Decimal] | None:
    """求电压窗口交集。

    Args:
        ports: 同一网络的所有端口。

    Returns:
        可用的闭区间，无公共电压时为空。
    """
    limits = [port.voltage_v for port in ports if port.voltage_v]
    low = max(v[0] for v in limits)
    high = min(v[1] for v in limits)
    return (low, high) if low <= high else None


def check_interfaces(
    networks: dict[str, list[Port]], external: set[str]
) -> tuple[Demand, dict, list[str], list[str]]:
    """核对接口、电压和供电余量，仅在整板输入端汇总一次功耗。

    Args:
        networks: 以目标网络名分组的模块接口。
        external: 与板外设备相连的网络。

    Returns:
        单路外部供电需求、逐网核算结果、硬冲突和缺项。
    """
    issues: list[str] = []
    missing: list[str] = []
    rails: list[Demand] = []
    details: dict[str, dict] = {}
    for name, ports in networks.items():
        kinds = {p.kind for p in ports}
        if len(kinds) != 1:
            issues.append(f"{name} 接口类型不匹配 {sorted(kinds)}。")
            continue
        kind = ports[0].kind
        line = details[name] = {"kind": kind, "external": name in external, "ports": len(ports)}
        if kind == "ground":
            continue
        drivers = [p for p in ports if p.direction == "out"]
        loads = [p for p in ports if p.direction == "in"]
        bidirectional = [p for p in ports if p.direction == "io"]
        if len(drivers) > 1 or (drivers and bidirectional):
            issues.append(f"{name} 存在多个驱动端或方向冲突。")
        if name not in external and (len(ports) == 1 or not drivers and not bidirectional):
            issues.append(f"{name} 缺少对端或外部接口声明。")
        voltage = _common_voltage(ports)
        if not voltage or any(p.voltage_v != voltage for p in drivers + bidirectional):
            issues.append(f"{name} 电压范围不兼容。")
        if voltage:
            line["voltage_v"] = [str(v) for v in voltage]
        if kind != "power":
            continue
        peak = sum((p.peak_ma for p in loads if p.peak_ma), Decimal(0))
        line["load_ma"] = str(peak)
        if drivers:
            margin = (drivers[0].peak_ma or Decimal(0)) - peak
            line["margin_ma"] = str(margin)
            if margin < 0:
                issues.append(f"{name} 累计峰值负载超出供电能力 {-margin} mA。")
        elif name in external:
            averages = [p.average_ma for p in loads if p.average_ma]
            average = sum(averages, Decimal(0)) if len(averages) == len(loads) else None
            rails.append(Demand(input_v=voltage, peak_ma=peak, average_ma=average))
    if len(rails) > 1:
        missing.append("多路外部供电需分别核算输入工况。")
    return rails[0] if len(rails) == 1 else Demand(), details, issues, missing
