"""调用 Ngspice 并按工程定义的物理量边界验收。"""

import math
import re
import shutil
import subprocess
import tempfile
from itertools import product
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from ..core import Name, StrictModel, digest
from ..models.schematic import SchematicData
from ..project.context import backend_at, design_inputs
from .values import nominal, passive_value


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
        sweep: 手工网表的独立 .param 变量与待测 SI 值，默认仅运行标称值。
        tolerances_pct: 自动 RC 支路按阻容位号给出的双向公差百分数。
    """

    metrics: dict[str, tuple[float, float]] = Field(min_length=1)
    lowpass: dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")], LowPass] = {}
    sweep: dict[
        Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")],
        Annotated[list[float], Field(min_length=1)],
    ] = {}
    tolerances_pct: dict[Name, Annotated[float, Field(gt=0, lt=100)]] = {}


def lowpass_deck(
    sheet: SchematicData, branches: dict[str, LowPass], deviations: dict[str, float] | None = None
) -> str:
    """从原生两端器件及采样脚生成互相独立的无负载阶跃模型。

    Args:
        sheet: 已回读的器件属性和实际网络。
        branches: 测量前缀与支路定义的映射。
        deviations: 按位号指定的实际偏差百分数，默认使用原理图标称值。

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
            raw = passive_value(part, ref, kind, by_pin, {other, out})
            if not raw:
                raise ValueError(f"{key} 的 {ref} 器件类型、标称值或网络连接不符。")
            scale = 1 + (deviations or {}).get(ref, 0) / 100
            values.append(nominal(raw, kind) * scale)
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


def corners(criteria: Limits) -> list[dict[str, float]]:
    """生成独立变量的全部边界组合，首项固定为标称工况。

    Args:
        criteria: 仿真模型和边界定义。

    Returns:
        参数绝对值或阻容偏差百分数的组合。

    Raises:
        ValueError: 变量类型与网表不符、位号无效或组合超过 64 组。
    """
    if (criteria.sweep and criteria.lowpass) or (criteria.tolerances_pct and not criteria.lowpass):
        raise ValueError("手工网表使用 sweep，自动 RC 支路使用 tolerances_pct。")
    parts = {ref for b in criteria.lowpass.values() for ref in (b.resistor, b.capacitor)}
    if criteria.tolerances_pct.keys() - parts:
        raise ValueError("公差位号未出现在 RC 支路中。")
    axes = criteria.sweep or {ref: [-tol, tol] for ref, tol in criteria.tolerances_pct.items()}
    if math.prod(map(len, axes.values())) > 64:
        raise ValueError("工况组合超过 64 组，请按功能拆分。")
    cases: list[dict[str, float]] = [{}]
    if axes:
        cases.extend(dict(zip(axes, values, strict=True)) for values in product(*axes.values()))
    return cases


def parameterize(deck: str, case: dict[str, float]) -> str:
    """只替换独立数值参数行，保留原网表中其他仿真语句。

    Args:
        deck: 原始网表。
        case: 以 SI 单位表示的指定工况。

    Returns:
        本工况的临时网表正文。

    Raises:
        ValueError: 缺少唯一的独立参数行。
    """
    for name, value in case.items():
        pattern = rf"(?im)^[ \t]*\.param[ \t]+{re.escape(name)}[ \t]*=[ \t]*[^\s;]+[ \t]*$"
        deck, count = re.subn(pattern, f".param {name}={value:.15g}", deck)
        if count != 1:
            raise ValueError(f"{name} 需要唯一的独立 .param 赋值行。")
    return deck


def run_case(executable: str, model: Path, folder: Path, criteria: Limits) -> dict[str, Any]:
    """执行单个工况并判定测量完整性与闭区间边界。

    Args:
        executable: Ngspice 程序路径。
        model: 该工况的网表。
        folder: 模型工作目录，用于解析相对包含路径。
        criteria: 指定测量范围。

    Returns:
        测量值、错误列表和网表指纹。

    Raises:
        ValueError: 模型超时或界限顺序错误。
    """
    before = digest(model)
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "simulation.log"
        try:
            process = subprocess.run(
                [executable, "-n", "-b", "-o", str(log), str(model)],
                cwd=folder,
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
        or digest(model) != before
    ):
        issues.append("仿真未成功结束或网表发生变化。")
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
    return {"measurements": readings, "issues": issues, "model_sha256": before}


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
    return simulate_circuit(project, circuit)


def simulate_circuit(
    project: Path, circuit: str, schematic: SchematicData | None = None
) -> dict[str, object]:
    """按已校验的原理图或独立手工网表运行仿真。

    Args:
        project: 产品根目录。
        circuit: 电路基本名称。
        schematic: 整机验收本轮已核对的原理图，单独调用时按需回读。

    Returns:
        本轮测量值、越界项及输入摘要。

    Raises:
        ValueError: 电路名、输入模型、测量边界无效或仿真超时。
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
    source = model
    context = None
    if criteria.lowpass:
        if model.exists():
            raise ValueError("自动提取与同名手工网表冲突，请明确选择一种模型。")
        context = design_inputs(project)
        backend = backend_at(project)
        source = backend.sources()[0]
    if not source.is_file():
        return {"status": "missing", "reason": f"缺少仿真输入 {source.name}"}
    source_before = digest(source)
    cases = corners(criteria)
    sheet = None
    if criteria.lowpass:
        sheet = schematic if schematic is not None else backend.read_rc_sheet()
        if not sheet:
            return {
                "status": "missing",
                "reason": "请提供工程清单和原生网表，或使用手工 .cir 模型。",
            }
        if sheet.get("sha256", source_before) != source_before or digest(source) != source_before:
            raise ValueError("原理图已变化，请重新回读后仿真。")
        if sheet.get("instances") or sheet.get("verification", {}).get("status", "pass") != "pass":
            raise ValueError("制造网表与工程清单或原生实例不一致。")
        if "verification" in sheet:
            for branch in criteria.lowpass.values():
                for ref in (branch.resistor, branch.capacitor):
                    if not sheet["components"].get(ref, {}).get("passive_kind"):
                        return {
                            "status": "missing",
                            "reason": f"{ref} 缺少唯一的两端阻容属性，请核对 ENET 的阻值或容值，或使用手工 .cir 模型。",
                        }
    deck = source.read_text(encoding="utf-8-sig") if criteria.sweep else ""
    results = []
    issues: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        for index, case in enumerate(cases):
            current = model
            if sheet is not None or case:
                current = Path(tmp) / f"case-{index}.cir"
                text = (
                    lowpass_deck(sheet, criteria.lowpass, case)
                    if sheet is not None
                    else parameterize(deck, case)
                )
                current.write_text(text, encoding="utf-8")
            result = run_case(executable, current, folder, criteria)
            results.append({"parameters": case, **result})
            issues.extend(f"工况 {index} {issue}" if index else issue for issue in result["issues"])
            if digest(source) != source_before or digest(limits) != limits_before:
                issues.append("仿真期间源文件发生变化。")
                break
    if context is not None and design_inputs(project) != context:
        issues.append("仿真期间工程或契约发生变化。")
    extra: dict[str, Any] = {}
    if len(cases) > 1:
        extrema = {}
        for key in criteria.metrics:
            values = [r["measurements"][key] for r in results if key in r["measurements"]]
            if values:
                extrema[key] = [min(values), max(values)]
        extra = {"cases": results, "extrema": extrema}
    return {
        "status": "fail" if issues else "pass",
        "measurements": results[0]["measurements"],
        "issues": issues,
        "model_sha256": results[0]["model_sha256"],
        "source_sha256": source_before,
        "limits_sha256": limits_before,
        **extra,
    }
