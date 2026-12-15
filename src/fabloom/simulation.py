"""调用 Ngspice 并按工程定义的物理量边界验收。"""

import math
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Annotated

from pydantic import Field

from .adapters.kicad.author import Name, StrictModel
from .adapters.kicad.read import digest, schematic_data
from .project import sources


class LowPass(StrictModel):
    """从原生网表提取的一阶低通支路。

    Attributes:
        source: 信号源焊盘，如 TP3.1。
        output: 采样引脚，如 U1.6。
        resistor: 串联电阻位号。
        capacitor: 对地电容位号。
        ground: 实际参考地网络，默认 GND。
        step_v: 正阶跃终值，单位为伏。
    """

    source: Name
    output: Name
    resistor: Name
    capacitor: Name
    ground: Name = "GND"
    step_v: float = Field(gt=0)


class Limits(StrictModel):
    """关键测量值的闭区间。

    Attributes:
        metrics: 测量变量名与其最小和最大允许值，采用 SI 单位。
        lowpass: 可选支路，指定后按原理图生成阶跃响应模型。
    """

    metrics: dict[str, tuple[float, float]] = Field(min_length=1)
    lowpass: dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")], LowPass] = {}


def nominal(text: str, component: str) -> float:
    """把 KiCad 常用阻容值换算为欧姆或法拉，区分兆与毫。

    Args:
        text: 带可选单位和 SI 前缀的正数。
        component: 原生符号类型 R 或 C。

    Returns:
        以 SI 单位表达的正有限标称值。

    Raises:
        ValueError: 数值、前缀或量纲无效。
    """
    suffix = r"(?:Ω|ohm|R)?" if component == "R" else "F?"
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([pnuµμmkKMG]?)" + suffix, text.strip())
    if not match:
        raise ValueError(f"无法识别 {component} 标称值 {text}")
    scales = {
        "": 1,
        "p": 1e-12,
        "n": 1e-9,
        "u": 1e-6,
        "µ": 1e-6,
        "μ": 1e-6,
        "m": 1e-3,
        "k": 1e3,
        "K": 1e3,
        "M": 1e6,
        "G": 1e9,
    }
    value = float(match[1]) * scales[match[2]]
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"阻容值必须为正有限数 {text}")
    return value


def lowpass_deck(sheet: dict, branches: dict[str, LowPass]) -> str:
    """从原生两端器件及采样脚生成互相独立的无负载阶跃模型。

    Args:
        sheet: KiCad XML 网表回读结果。
        branches: 测量前缀与支路定义的映射。

    Returns:
        Ngspice 网表，包含半幅延迟和十倍时间常数处的电压。

    Raises:
        ValueError: 错接、额外负载、量纲错误或支路时间尺度差异过大。
    """
    nets = sheet["nets"]
    by_pin = {pin: net for net, pins in nets.items() for pin in pins}
    lines = ["Fabloom RC step response"]
    timings = []
    for index, (key, branch) in enumerate(branches.items(), 1):
        source, out = by_pin.get(branch.source), by_pin.get(branch.output)
        if not source or not out or len({source, out, branch.ground}) != 3:
            raise ValueError(f"{key} 输入、输出或参考地不独立。")
        values = []
        for ref, kind, other in (
            (branch.resistor, "R", source),
            (branch.capacitor, "C", branch.ground),
        ):
            part = sheet["components"].get(ref, {})
            ends = {by_pin.get(f"{ref}.1"), by_pin.get(f"{ref}.2")}
            if part.get("symbol") != f"Device:{kind}" or ends != {other, out}:
                raise ValueError(f"{key} 的 {ref} 符号或网络连接不符。")
            values.append(nominal(part["value"], kind))
        if len(nets[out]) != 3 or branch.output.split(".")[0] in (
            branch.capacitor,
            branch.resistor,
        ):
            raise ValueError(f"{key} 的采样端有额外负载或未接采样脚。")
        resistance, capacitance = values
        tau = resistance * capacitance
        if not math.isfinite(tau) or tau <= 0:
            raise ValueError(f"{key} 时间常数超出范围。")
        timings.append(tau)
        lines.extend(
            [
                f"V{index} i{index} 0 PULSE(0 {branch.step_v} {tau:.12g} {tau * 1e-5:.12g} {tau * 1e-5:.12g} {tau * 12:.12g} {tau * 24:.12g})",
                f"R{index} i{index} o{index} {resistance:.12g}",
                f"C{index} o{index} 0 {capacitance:.12g}",
                f".meas tran {key}_t50 TRIG v(i{index}) VAL={branch.step_v / 2} RISE=1 TARG v(o{index}) VAL={branch.step_v / 2} RISE=1",
                f".meas tran {key}_v FIND v(o{index}) AT={11 * tau:.12g}",
            ]
        )
    if max(timings) > 100 * min(timings):
        raise ValueError("支路时间常数相差超过百倍，请分别仿真。")
    lines.extend([f".tran {min(timings) / 100:.12g} {max(timings) * 12:.12g}", ".end", ""])
    return "\n".join(lines)


def simulate(project: Path, circuit: str) -> dict[str, object]:
    """仿真项目内指定电路，核对实际测量结果及相应边界。

    Args:
        project: 产品根目录。
        circuit: 仿真文件的基本名称，省略 .cir 后缀。

    Returns:
        实际读数、缺失项、越界项和模型指纹。

    Raises:
        ValueError: 输入文件名无效、仿真超时或边界配置无效。
    """
    if not re.fullmatch(r"[\w-]+", circuit):
        raise ValueError("仿真名称应由文字、数字、下划线或短横线组成。")
    folder = project.resolve() / "simulation"
    model = folder / f"{circuit}.cir"
    limits = folder / f"{circuit}.json"
    executable = shutil.which("ngspice")
    if not executable or not limits.is_file():
        return {"status": "missing", "reason": "请检查 Ngspice、仿真网表和同名测量边界文件。"}
    limits_before = digest(limits)
    criteria = Limits.model_validate_json(limits.read_bytes())
    source = sources(project)[0] if criteria.lowpass else model
    if not source.is_file():
        return {"status": "missing", "reason": f"缺少仿真输入 {source.name}"}
    source_before = digest(source)
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "simulation.log"
        if criteria.lowpass:
            if model.exists():
                raise ValueError("自动提取与同名手工网表冲突，请明确选择一种模型。")
            model = Path(tmp) / "lowpass.cir"
            model.write_text(
                lowpass_deck(schematic_data(source), criteria.lowpass), encoding="ascii"
            )
        before = digest(model)
        try:
            process = subprocess.run(
                [executable, "-n", "-b", "-o", str(log), model.name],
                cwd=model.parent,
                capture_output=True,
                timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Ngspice 超时。") from exc
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    issues = []
    if (
        process.returncode
        or re.search(r"(?im)^\s*(error|fatal)|measurement .*failed", text)
        or digest(source) != source_before
        or digest(limits) != limits_before
    ):
        issues.append("仿真未成功结束或源文件发生变化。")
    readings = {}
    for name, (lower, upper) in criteria.metrics.items():
        if lower > upper:
            raise ValueError(f"{name} 最小值大于最大值。")
        matches = re.findall(rf"(?im)^\s*{re.escape(name)}\s*=\s*([-+0-9.e]+)(?:\s|$)", text)
        if len(matches) != 1:
            issues.append(f"{name} 测量缺失或重复")
            continue
        value = float(matches[0])
        if not math.isfinite(value):
            issues.append(f"{name} 结果不是有限数")
            continue
        readings[name] = value
        if not lower <= value <= upper:
            issues.append(f"{name}={value} 超出 [{lower}, {upper}]")
    return {
        "status": "fail" if issues else "pass",
        "measurements": readings,
        "issues": issues,
        "model_sha256": before,
        "source_sha256": source_before,
        "limits_sha256": limits_before,
    }
