"""按原生网表、引脚功能矩阵和手册判据核对电气工况。"""

import re
from typing import Annotated, Any, Literal

from pydantic import Field, NonNegativeFloat, PositiveFloat

from .adapters.kicad.author import Name, StrictModel
from .datasheets import NUMBER, UNIT, Citation, parameter_row, unit_name
from .simulation import nominal

Direction = Literal["in", "out", "io"]
Endpoint = Annotated[str, Field(pattern=r"^[^.\s]+\.[^.\s]+$")]


class Report(StrictModel):
    """同一次约束核验的诊断与工程量。

    Attributes:
        citations: 由证据编号索引的原厂参数。
        issues: 确认违反约束的项目。
        missing: 缺少的输入或原生事实。
        manual_review: 需人工确认的模型和证据。
        results: 按规则保存的测量值、裕量和依据。
    """

    citations: dict[str, Citation]
    issues: list[str] = []
    missing: list[str] = []
    manual_review: list[str] = []
    results: list[dict] = []

    @property
    def status(self) -> str:
        """按确认违例、缺少证据、待核工况的优先级汇总结果。

        Returns:
            适用于工程约束和候选选型的共用结论。
        """
        if self.issues:
            return "fail"
        if self.missing:
            return "missing"
        return "manual_review" if self.manual_review else "pass"

    def record(self, kind: str, target: str, evidence: list[str], **values: Any) -> None:
        """登记规则结果，并检查每个引用是否有对应参数。

        Args:
            kind: 规则类别。
            target: 网络、位号或物理引脚。
            evidence: 手册参数编号，允许引用多份手册。
            **values: 该项的工况、判据和实测或计算结果。
        """
        for key in evidence:
            if key not in self.citations:
                self.missing.append(f"{target} 缺少参数证据 {key}")
        self.results.append({"kind": kind, "target": target, "evidence": evidence, **values})

    def require_source(
        self,
        pin: str,
        key: str,
        *limits: float,
        units: tuple[str, ...] = (),
        columns: tuple[Literal["min", "typ", "max", "value"], ...] = (),
    ) -> None:
        """防止跨型号错用参数或把引文中不存在的数值当作手册限值。

        Args:
            pin: 原生物理引脚或位号。
            key: 手册参数编号。
            *limits: 使用原表单位表达的数值，省略时只检查位号。
            units: 各限值的预期单位，按传入顺序逐个比对。
            columns: 对应的限定列，按 min、max、typ 或 value 严格核对。
        """
        item = self.citations.get(key)
        if item is None:
            self.missing.append(f"{pin} 缺少参数证据 {key}")
            return
        if item.ref != pin.partition(".")[0]:
            self.issues.append(f"{pin} 错用了 {item.ref} 的参数 {key}")
        if not limits:
            return
        row = parameter_row(item.header, item.quote) if item.header else None
        if item.header and not row:
            self.issues.append(f"{pin} 的 {key} 缺少可复核的参数列。")
            return
        if not row or not columns:
            self.manual_review.append(f"{pin} 的 {key} 需核对参数列、单位及工况。")
        # 旧引文可能缺少表头。跳过型号、引脚名和封装编号中的数字，保留独立数值。
        tokens: dict[float, set[str]] = {}
        for match in re.finditer(rf"(?<![\w.−+–-])({NUMBER})\s*({UNIT})?(?![\w.])", item.quote):
            value = float(match[1].replace("−", "-").replace("–", "-"))
            tokens.setdefault(value, set()).add(unit_name(match[2] or ""))
        for index, limit in enumerate(limits):
            unit = unit_name(units[index]) if units else ""
            if row and columns:
                if row.unit != unit or row.values.get(columns[index]) != limit:
                    self.issues.append(
                        f"{pin} 的限值 {limit:g} {unit} 未在 {key} 的 {columns[index]} 列找到。"
                    )
            elif limit not in tokens or (unit and not tokens[limit].intersection({"", unit})):
                self.issues.append(
                    f"{pin} 的限值 {limit:g} {unit} 未在 {key} 引文中找到，请核对数值和单位。"
                )


class Capability(StrictModel):
    """按物理引脚定义的可用功能及启动要求。

    Attributes:
        symbol: KiCad 引脚名，省略自动附加的引脚号。
        evidence: 该器件的手册引脚表编号。
        functions: 允许的角色及方向，io 表示双向能力。
        gpio: 手册 GPIO 号，普通器件可省略。
        reserved: 保留或禁止连接的引脚，默认否。
        boot: 复位采样时需要的上拉或下拉，省略表示无此约束。
        resources: 角色到独占外设信号的映射，同控制器内不得冲突。
    """

    symbol: Name
    evidence: Name
    functions: dict[Name, Direction] = {}
    gpio: int | None = Field(default=None, ge=0)
    reserved: bool = False
    boot: Literal["up", "down"] | None = None
    resources: dict[Name, Name] = {}


class Supply(StrictModel):
    """供电脚的保证工作范围和应用边界。

    Attributes:
        pin: 原生电源脚。
        evidence: 供电范围参数编号。
        allowed_v: 手册推荐最小值、最大值，单位为伏。
        actual_v: 计入容差、纹波后的最小值、最大值，单位为伏。
    """

    pin: Endpoint
    evidence: Name
    allowed_v: tuple[float, float]
    actual_v: tuple[float, float]


class Logic(StrictModel):
    """单方向数字电平和驱动预算，双向接口分别填写两个方向。

    Attributes:
        driver: 驱动引脚。
        receiver: 接收引脚。
        evidence: 依次为输出、输入参数编号。
        voh_min_v: 保证的高电平下限，单位为伏。
        vol_max_v: 保证的低电平上限，单位为伏。
        vih_min_v: 输入高电平阈值，单位为伏。
        vil_max_v: 输入低电平阈值，单位为伏。
        drive_ma: 上述保证条件下的驱动能力，单位为毫安。
        load_ma: 整网最坏负载，单位为毫安。
    """

    driver: Endpoint
    receiver: Endpoint
    evidence: tuple[Name, Name]
    voh_min_v: float
    vol_max_v: float
    vih_min_v: float
    vil_max_v: float
    drive_ma: PositiveFloat
    load_ma: NonNegativeFloat


class Bias(StrictModel):
    """外部偏置电阻及其公差约束。

    Attributes:
        pin: 受控引脚。
        evidence: 对应的启动或接口要求。
        direction: 上拉 up 或下拉 down。
        rail: 偏置另一端所接的电源或地网。
        rail_v: 偏置电源电压，地为零伏。
        resistor: 原理图电阻位号。
        ohm: 应用允许的阻值闭区间，单位为欧姆。
        tolerance_pct: 电阻双向公差百分数。
        capacitance_pf: 选填总线最大电容，单位为皮法。
        rise_ns: 选填 30% 至 70% 最大上升时间，单位为纳秒。
        sink_ma: 选填最大可灌电流，单位为毫安。
    """

    pin: Endpoint
    evidence: Name
    direction: Literal["up", "down"]
    rail: Name
    rail_v: NonNegativeFloat
    resistor: Name
    ohm: tuple[PositiveFloat, PositiveFloat]
    tolerance_pct: float = Field(ge=0, lt=100)
    capacitance_pf: PositiveFloat | None = None
    rise_ns: PositiveFloat | None = None
    sink_ma: PositiveFloat | None = None


class Rating(StrictModel):
    """器件额定值和降额预算。

    Attributes:
        ref: 受检器件位号。
        evidence: 指定额定值的参数编号。
        unit: 物理量单位，例如 V、mA、W、℃。
        rating: 手册额定值。
        worst: 最坏工况的应力，与额定值同单位。
        utilization: 最大使用比例，默认为 1。
    """

    ref: Name
    evidence: Name
    unit: Name
    rating: PositiveFloat
    worst: NonNegativeFloat
    utilization: float = Field(default=1, gt=0, le=1)


class Regulator(StrictModel):
    """线性稳压器的持续和峰值工况。

    Attributes:
        ref: 稳压器位号。
        evidence: 热阻与最高结温的参数编号，依次填写。
        input_v: 最高持续输入电压，单位为伏。
        output_v: 最低输出电压，单位为伏。
        average_a: 平均输出电流，单位为安。
        peak_a: 峰值输出电流，单位为安。
        ambient_c: 最高环境温度，单位为摄氏度。
        theta_ja: 指定板条件下的结到环境热阻，单位为摄氏度每瓦。
        max_junction_c: 允许的结温上限，单位为摄氏度。
    """

    ref: Name
    evidence: tuple[Name, Name]
    input_v: PositiveFloat
    output_v: PositiveFloat
    average_a: NonNegativeFloat
    peak_a: PositiveFloat
    ambient_c: float
    theta_ja: PositiveFloat
    max_junction_c: float


class Clamp(StrictModel):
    """保护件钳位和受保护器件绝对最大值的配合。

    Attributes:
        protector: 保护件信号脚。
        protected: 受保护引脚。
        evidence: 钳位值和绝对最大值的参数编号。
        clamp_v: 指定脉冲下的钳位电压，单位为伏。
        absolute_v: 被保护引脚的绝对最大电压，单位为伏。
        typical: 仅有典型值时须通过样板复核，默认为真。
    """

    protector: Endpoint
    protected: Endpoint
    evidence: tuple[Name, Name]
    clamp_v: PositiveFloat
    absolute_v: PositiveFloat
    typical: bool = True


class Electrical(StrictModel):
    """与原生网表交叉核对的工程约束，各组默认留空。

    Attributes:
        pinmux: 物理脚到功能矩阵的映射。
        supplies: 供电检查。
        logic: 数字接口预算。
        bias: 上下拉与启动状态。
        ratings: 器件额定值和降额。
        regulators: 稳压器功耗与结温。
        clamps: 过压保护配合。
    """

    pinmux: dict[Endpoint, Capability] = {}
    supplies: list[Supply] = []
    logic: list[Logic] = []
    bias: list[Bias] = []
    ratings: list[Rating] = []
    regulators: list[Regulator] = []
    clamps: list[Clamp] = []


def assignment_issues(assignments: list[dict], sheet: dict | None) -> list[str]:
    """核对基础引脚契约，供独立电气检查和旧工程共用。

    Args:
        assignments: 引脚契约列表，保留重复项供诊断。
        sheet: 原生网表，尚未绘图时只检查契约内部一致性。

    Returns:
        重复分配、同网电平、原生功能和连接差异。
    """
    issues = []
    seen: set[str] = set()
    gpios: set[tuple[str, str, int]] = set()
    levels: dict[str, float] = {}
    for entry in assignments:
        pin, net = entry["pin"], entry["net"]
        gpio = entry.get("gpio")
        if gpio is not None:
            controller = pin.partition(".")[0]
            function = (sheet or {}).get("functions", {}).get(pin, "").split("/")[0].split("_")[0]
            # PA0 与 PB0 分属两个端口，IO4 和 GPIO4 则是同一种扁平编号。
            number = re.fullmatch(r"(GPIO|IO|P[A-Z])(\d+)", function)
            port = number[1] if number and number[1].startswith("P") else ""
            identity = (controller, port, gpio)
            if identity in gpios:
                issues.append(f"{controller} 重复使用 GPIO{gpio}")
            gpios.add(identity)
            if number and int(number[2]) != gpio:
                issues.append(f"{pin} 原生引脚为 {function}，契约为 GPIO{gpio}")
        if pin in seen:
            issues.append(f"重复分配引脚 {pin}")
        seen.add(pin)
        if levels.setdefault(net, entry["voltage_v"]) != entry["voltage_v"]:
            issues.append(f"同网电平冲突 {net}")
        if sheet and pin not in sheet["nets"].get(net, []):
            issues.append(f"原理图中的 {pin} 与契约 {net} 不符")
    return issues


def check_pinmux(
    spec: Electrical, pins: dict[str, dict], sheet: dict, nets: dict[str, str], report: Report
) -> None:
    """比对符号、焊盘、契约角色、方向、启动状态和独占外设。

    Args:
        spec: 引脚矩阵和偏置约束。
        pins: 按物理脚索引的引脚契约。
        sheet: 已回读的原理图。
        nets: 物理脚到真实网名的映射。
        report: 本次核验结果，原位追加诊断。
    """
    used: dict[tuple[str, str], str] = {}
    if spec.pinmux:
        for name, declared in pins.items():
            if name not in spec.pinmux and (
                declared.get("gpio") is not None or declared.get("direction")
            ):
                report.missing.append(f"{name} 缺少对应的引脚能力矩阵。")
    for pin, cap in spec.pinmux.items():
        ref, number = pin.split(".")
        report.require_source(pin, cap.evidence)
        assignment = pins.get(pin)
        function = sheet["functions"].get(pin, "").removesuffix("_" + number)
        report.record(
            "pinmux",
            pin,
            [cap.evidence],
            symbol=function,
            net=nets.get(pin),
            role=(assignment or {}).get("role"),
            capability=cap.model_dump(),
        )
        if function and function != cap.symbol:
            report.issues.append(f"{pin} 原生引脚 {function} 与手册矩阵 {cap.symbol} 不符。")
        if cap.reserved:
            if assignment or (pin in nets and not nets[pin].startswith("unconnected-(")):
                report.issues.append(f"{pin} 为保留引脚，禁止分配。")
            if not function:
                report.manual_review.append(f"{pin} 保留脚未出现在网表中，需复核符号。")
            continue
        if not assignment or not function:
            report.missing.append(f"{pin} 的引脚契约或原生功能名")
            continue
        role = assignment.get("role", "signal")
        if cap.gpio != assignment.get("gpio"):
            report.issues.append(f"{pin} GPIO 编号与契约不符。")
        direction = assignment.get("direction")
        if role not in cap.functions:
            report.issues.append(f"{pin} 不支持 {role} 功能。")
        elif not direction:
            report.missing.append(f"{pin} 的 direction")
        elif cap.functions[role] not in (direction, "io"):
            report.issues.append(f"{pin} 的 {role} 方向不支持 {direction}。")
        resource = cap.resources.get(role)
        if resource and used.setdefault((ref, resource), pin) != pin:
            report.issues.append(f"{pin} 与 {used[ref, resource]} 冲突，重复使用 {resource}。")
        if cap.boot:
            biases = {item.direction for item in spec.bias if item.pin == pin}
            if not biases:
                report.missing.append(f"{pin} 启动偏置证据")
            elif biases != {cap.boot}:
                report.issues.append(f"{pin} 启动偏置与要求 {cap.boot} 不符。")


def check_bias(
    item: Bias, sheet: dict, nets: dict[str, str], pins: dict[str, dict], report: Report
) -> None:
    """按实际阻值两端的公差分别计算上升时间和灌电流。

    Args:
        item: 一条偏置设计要求。
        sheet: 原理图网表。
        nets: 物理脚到真实网名的映射。
        pins: 已登记的引脚电压。
        report: 本次核验结果。
    """
    report.require_source(item.pin, item.evidence)
    ref = item.resistor
    part = sheet["components"].get(ref, {})
    net = nets.get(item.pin)
    ends = {nets.get(f"{ref}.1"), nets.get(f"{ref}.2")}
    if not net or net == item.rail or ends != {net, item.rail} or part.get("symbol") != "Device:R":
        report.issues.append(f"{item.pin} 的 {ref} 未正确连接到 {item.rail}。")
        return
    known = {pin["voltage_v"] for pin in pins.values() if pin["net"] == item.rail}
    if item.rail == "GND":
        known.add(0)
    if not known:
        report.missing.append(f"{item.rail} 偏置电压契约")
    if (known and known != {item.rail_v}) or (item.direction == "up") != (item.rail_v > 0):
        report.issues.append(f"{ref} 偏置方向或电压与 {item.rail} 不符。")
    value = nominal(part["value"], "R")
    low, high = value * (1 - item.tolerance_pct / 100), value * (1 + item.tolerance_pct / 100)
    if low < item.ohm[0] or high > item.ohm[1]:
        report.issues.append(f"{ref} 公差范围 {low:g} 至 {high:g} Ω 越界。")
    sink = 1000 * item.rail_v / low
    if item.sink_ma is not None and sink > item.sink_ma:
        report.issues.append(f"{ref} 最坏灌电流 {sink:g} mA 超限。")
    rise = None
    if item.capacitance_pf is not None or item.rise_ns is not None:
        if item.direction != "up" or not item.capacitance_pf or not item.rise_ns:
            report.missing.append(f"{ref} 上拉、电容或上升时间判据")
        else:
            # 一阶 RC 从 30% 上升至 70% 的时间为 ln(7/3)·RC。
            rise = 0.84729786 * high * item.capacitance_pf / 1000
            if rise > item.rise_ns:
                report.issues.append(f"{ref} 上升时间 {rise:g} ns 超限。")
    report.record(
        "bias", item.pin, [item.evidence], resistor=ref, ohm=[low, high], rise_ns=rise, sink_ma=sink
    )


def check_electrical(
    spec: Electrical, assignments: list[dict], sheet: dict, report: Report
) -> None:
    """计算手册工作边界、绝对额定值和最坏工况下的裕量。

    Args:
        spec: 工程声明的约束。
        assignments: 通过格式校验的引脚契约。
        sheet: 原生原理图及网表。
        report: 本次核验结果。
    """
    nets = {pin: net for net, ends in sheet["nets"].items() for pin in ends}
    pins = {item["pin"]: item for item in assignments}
    report.issues.extend(assignment_issues(assignments, sheet))
    check_pinmux(spec, pins, sheet, nets, report)
    for supply in spec.supplies:
        pin = supply.pin
        report.require_source(
            pin, supply.evidence, *supply.allowed_v, units=("V", "V"), columns=("min", "max")
        )
        citation = report.citations.get(supply.evidence)
        if citation and citation.header:
            description = f"{citation.section} {citation.parameter} {citation.quote}"
            if re.search(r"absolute[ -]+maximum|绝对最大", description, re.I) or not re.search(
                r"supply voltage|input voltage|voltage supply|供电电压|输入电压|电源电压",
                citation.quote,
                re.I,
            ):
                report.issues.append(f"{pin} 的 {supply.evidence} 需要推荐供电电压参数行。")
            elif not re.search(
                r"recommended operating|electrical (?:specifications|characteristics)|推荐工作|电气特性",
                citation.section,
                re.I,
            ):
                report.manual_review.append(
                    f"{pin} 的 {supply.evidence} 须核对推荐工作条件所在章节。"
                )
        low, high = supply.actual_v
        margin = min(low - supply.allowed_v[0], supply.allowed_v[1] - high)
        if pin not in pins or pin not in nets:
            report.missing.append(f"{pin} 供电引脚或电压契约")
        elif not low <= pins[pin]["voltage_v"] <= high:
            report.issues.append(f"{pin} 供电网络或电压与工况不符。")
        if low > high or margin < 0:
            report.issues.append(f"{pin} 供电范围越界，裕量 {margin:g} V。")
        report.record("supply", pin, [supply.evidence], margin_v=margin, actual_v=supply.actual_v)
    for link in spec.logic:
        report.require_source(
            link.driver,
            link.evidence[0],
            link.voh_min_v,
            link.vol_max_v,
            link.drive_ma,
            units=("V", "V", "mA"),
        )
        report.require_source(
            link.receiver, link.evidence[1], link.vih_min_v, link.vil_max_v, units=("V", "V")
        )
        high_margin = link.voh_min_v - link.vih_min_v
        low_margin = link.vil_max_v - link.vol_max_v
        drive = link.drive_ma - link.load_ma
        pair = f"{link.driver} → {link.receiver}"
        if (
            pins.get(link.driver, {}).get("direction") == "in"
            or pins.get(link.receiver, {}).get("direction") == "out"
        ):
            report.issues.append(f"{pair} 与引脚契约的收发方向矛盾。")
        if (
            link.driver == link.receiver
            or not nets.get(link.driver)
            or nets.get(link.driver) != nets.get(link.receiver)
        ):
            report.issues.append(f"{pair} 缺少有效的同网连接。")
        if min(high_margin, low_margin, drive) < 0 or link.vih_min_v <= link.vil_max_v:
            report.issues.append(f"{pair} 电平或驱动裕量不足。")
        report.record(
            "logic",
            pair,
            list(link.evidence),
            high_margin_v=high_margin,
            low_margin_v=low_margin,
            drive_margin_ma=drive,
        )
    for bias in spec.bias:
        check_bias(bias, sheet, nets, pins, report)
    for rating in spec.ratings:
        report.require_source(
            rating.ref, rating.evidence, rating.rating, units=(rating.unit,), columns=("max",)
        )
        remaining = rating.rating * rating.utilization - rating.worst
        if remaining < 0:
            report.issues.append(f"{rating.ref} 超出降额预算 {-remaining:g} {rating.unit}。")
        report.record("rating", rating.ref, [rating.evidence], margin=remaining, unit=rating.unit)
    for ldo in spec.regulators:
        report.require_source(
            ldo.ref, ldo.evidence[0], ldo.theta_ja, units=("°C/W",), columns=("max",)
        )
        report.require_source(
            ldo.ref, ldo.evidence[1], ldo.max_junction_c, units=("°C",), columns=("max",)
        )
        drop = ldo.input_v - ldo.output_v
        power = drop * ldo.average_a
        junction = ldo.ambient_c + power * ldo.theta_ja
        if drop < 0 or ldo.peak_a < ldo.average_a or junction > ldo.max_junction_c:
            report.issues.append(f"{ldo.ref} 稳压工况无效或预计结温 {junction:g} ℃ 越界。")
        report.record(
            "regulator",
            ldo.ref,
            list(ldo.evidence),
            average_w=power,
            peak_w=drop * ldo.peak_a,
            junction_c=junction,
        )
        report.manual_review.append(f"{ldo.ref} 热估算忽略静态电流，需核对板级散热和峰值持续时间。")
    for clamp in spec.clamps:
        report.require_source(
            clamp.protector,
            clamp.evidence[0],
            clamp.clamp_v,
            units=("V",),
            columns=("typ" if clamp.typical else "max",),
        )
        report.require_source(
            clamp.protected, clamp.evidence[1], clamp.absolute_v, units=("V",), columns=("max",)
        )
        if (
            not nets.get(clamp.protector)
            or nets.get(clamp.protector) != nets.get(clamp.protected)
            or clamp.protected == clamp.protector
        ):
            report.issues.append(f"{clamp.protector} 与受保护脚 {clamp.protected} 的连接无效。")
        remaining = clamp.absolute_v - clamp.clamp_v
        report.record(
            "clamp",
            clamp.protected,
            list(clamp.evidence),
            margin_v=remaining,
            typical=clamp.typical,
        )
        if clamp.typical or remaining < 0:
            target = report.manual_review if clamp.typical else report.issues
            target.append(
                f"{clamp.protector} 钳位 {clamp.clamp_v:g} V，{clamp.protected} 绝对上限 {clamp.absolute_v:g} V，裕量 {remaining:g} V，需实测引脚瞬态。"
            )
