"""用临时手册、隔离工程和故障输入验证手册约束的完整调用路径。"""

import json
import shutil
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from typer.testing import CliRunner

from fabloom.cli import app
from fabloom.core.storage import write_json
from fabloom.engineering.electrical import check_electrical
from fabloom.engineering.routing import check_routing
from fabloom.engineering.simulation import (
    Limits,
    corners,
    lowpass_deck,
    parameterize,
    simulate,
    simulate_circuit,
)
from fabloom.models.documents import Citation, pdf_path
from fabloom.models.electrical import Electrical
from fabloom.models.evidence import Report
from fabloom.models.routing import Routing
from fabloom.project import initialize, inspect_design, sources
from fabloom.sourcing.datasheets import fetch_datasheet, search_datasheets
from fabloom.verification import check_constraints

SPICE = pytest.mark.skipif(not shutil.which("ngspice"), reason="需要 Ngspice")


def test_pdf_search_and_import(tmp_path: Path, manual: bytes) -> None:
    """验证原厂文本检索、物理页码、独占下载与目录边界。

    Args:
        tmp_path: 临时产品目录。
        manual: 单页 PDF 字节。
    """
    initialize(tmp_path)
    source = "https://example.org/sensor.pdf"
    response = httpx.Response(
        200,
        content=manual,
        request=httpx.Request("GET", source),
    )
    with patch("fabloom.sourcing.datasheets.httpx.stream") as request:
        request.return_value.__enter__.return_value = response
        imported = fetch_datasheet(tmp_path, source, "sensor.pdf")
        with pytest.raises(FileExistsError):
            fetch_datasheet(tmp_path, source, "sensor.pdf")
    result = CliRunner().invoke(
        app, ["datasheet", str(tmp_path), "supply voltage", "--page", "1", "--limit", "1"]
    )
    assert result.exit_code == 0, result.output
    match = json.loads(result.stdout)["matches"][0]
    assert match["page"] == 1 and match["sha256"] == imported["sha256"]
    assert "3.6 V" in match["quantities"]
    assert search_datasheets(tmp_path, "不存在", page=1)["status"] == "missing"
    assert check_constraints(tmp_path)["status"] == "missing"
    for name in ("../sensor.pdf", "C:\\sensor.pdf", "sensor.pdf:stream.pdf", "other.txt"):
        with pytest.raises(ValueError):
            pdf_path(tmp_path, name)


def test_mismatch_and_boot() -> None:
    """分别定位复用、方向、启动电平和电气工况故障。"""
    assignments = [
        {"pin": f"U1.{i}", "role": "data", "net": "LINE", "direction": "out", "voltage_v": 3.3}
        for i in range(1, 5)
    ]
    matrix = {
        row["pin"]: {
            "symbol": "IO",
            "evidence": "limits",
            "functions": {"data": "in"},
            "resources": {"data": "port"},
        }
        for row in assignments
    }
    matrix["U1.1"]["boot"] = "down"
    matrix["U1.3"]["reserved"] = True
    matrix["U1.4"]["functions"] = {}
    spec = Electrical.model_validate(
        {
            "pinmux": matrix,
            "supplies": [
                {
                    "pin": "U1.1",
                    "evidence": "limits",
                    "actual_v": [3.2, 3.4],
                    "allowed_v": [1.8, 3.3],
                }
            ],
            "bias": [
                {
                    "pin": "U1.1",
                    "evidence": "limits",
                    "direction": "up",
                    "rail": "VCC",
                    "rail_v": 3.3,
                    "resistor": "R1",
                    "ohm": [900, 1100],
                    "tolerance_pct": 1,
                }
            ],
            "ratings": [
                {
                    "ref": "U1",
                    "evidence": "limits",
                    "unit": "V",
                    "rating": 3.6,
                    "worst": 3.4,
                    "utilization": 0.9,
                }
            ],
            "regulators": [
                {
                    "ref": "U1",
                    "evidence": ["limits", "limits"],
                    "input_v": 5,
                    "output_v": 3.3,
                    "average_a": 0.2,
                    "peak_a": 0.5,
                    "ambient_c": 100,
                    "theta_ja": 100,
                    "max_junction_c": 125,
                }
            ],
            "clamps": [
                {
                    "protector": "U1.1",
                    "protected": "U1.2",
                    "evidence": ["limits", "limits"],
                    "clamp_v": 6,
                    "absolute_v": 5,
                    "typical": False,
                }
            ],
        }
    )
    sheet = {
        "nets": {"LINE": list(matrix)},
        "functions": dict.fromkeys(matrix, "IO"),
        "components": {},
    }
    report = Report(
        citations={
            "limits": Citation(
                ref="U1", page=1, section="测试", parameter="范围", quote="1.8 3.3 3.6 V"
            )
        }
    )
    check_electrical(spec, assignments, sheet, report)
    for message in (
        "冲突",
        "启动偏置",
        "保留",
        "不支持 data",
        "方向",
        "供电范围",
        "降额",
        "钳位",
        "结温",
        "R1 未正确",
    ):
        assert any(message in issue for issue in report.issues), message


def test_logic_and_drive() -> None:
    """核对数字输出保证值与输入阈值以及同网驱动余量。"""
    report = Report(
        citations={
            k: Citation(
                ref=k, page=1, section="测试", parameter="模拟量", quote="3.0 0.4 8 2.4 0.8"
            )
            for k in ("A", "B")
        }
    )
    config = Electrical.model_validate(
        {
            "logic": [
                {
                    "driver": "A.1",
                    "receiver": "B.1",
                    "evidence": ["A", "B"],
                    "voh_min_v": 3,
                    "vol_max_v": 0.4,
                    "vih_min_v": 2.4,
                    "vil_max_v": 0.8,
                    "drive_ma": 8,
                    "load_ma": 9,
                }
            ]
        }
    )
    check_electrical(config, [], {"nets": {"data": ["A.1", "B.1"]}}, report)
    assert report.results[0]["high_margin_v"] == pytest.approx(0.6)
    assert report.results[0]["drive_margin_ma"] == -1
    assert "驱动裕量" in report.issues[0]


def test_plane_gap_and_integrity() -> None:
    """复核跨实填铜缺口、阻抗、长度差、串扰间距及载流不足。"""
    config = Routing.model_validate(
        {
            "returns": [{"net": "A", "layer": "F.Cu", "plane": "B.Cu", "evidence": "limits"}],
            "signals": [
                {
                    "net": "A",
                    "height_mm": 0.15,
                    "er": 4.2,
                    "impedance_ohm": [45, 55],
                    "delay_ps": 50,
                    "match_net": "B",
                    "skew_mm": 0.1,
                    "evidence": "limits",
                }
            ],
            "separation": [
                {"victim": "A", "aggressor": "B", "clearance_mm": 0.2, "evidence": "limits"}
            ],
            "power": [
                {
                    "net": "A",
                    "current_a": 2,
                    "copper_um": 18,
                    "rise_c": 10,
                    "ambient_c": 40,
                    "drop_mv": 5,
                    "evidence": "limits",
                }
            ],
        }
    )
    board = {
        "tracks": [
            {
                "net": net,
                "start": [0, y],
                "end": [length, y],
                "mid": [],
                "layer": ["F.Cu"],
                "width": [0.1],
            }
            for net, y, length in [("A", 0, 10), ("B", 0.2, 9)]
        ],
        "via_count": {},
        "pads": {},
        "filled_copper": [
            {"layer": "B.Cu", "net": "GND", "points": [[x, -1], [x + 4, -1], [x + 4, 1], [x, 1]]}
            for x in [0, 6]
        ],
    }
    report = Report(
        citations={
            "limits": Citation(ref="A", page=1, section="测试", parameter="约束", quote="示例")
        }
    )
    check_routing(config, board, report)
    values = {r["kind"]: r for r in report.results}
    assert values["return"]["gaps"][0]["length_mm"] == 2
    assert values["signal"]["skew_mm"] == 1
    assert values["separation"]["gap_mm"] == pytest.approx(0.1)
    assert values["power"]["required_mm"] > 0.1
    for message in ("投影缺口", "间距不足", "工况要求", "长度差", "估算时延"):
        assert any(message in issue for issue in report.issues)


@SPICE
def test_transient_sweep(tmp_path: Path) -> None:
    """运行八组角点和标称工况，确认仅角点失败也会影响总判定。

    Args:
        tmp_path: 隔离仿真目录。
    """
    folder = tmp_path / "simulation"
    folder.mkdir()
    (folder / "transient.cir").write_text(
        """Divider
.param input_v=5
.param upper=1000
.param lower=1000
V1 supply 0 {input_v}
R1 supply out {upper}
R2 out 0 {lower}
.tran 1u 10u
.meas tran vmin min v(out)
.end
""",
        encoding="utf8",
    )
    write_json(
        folder / "transient.json",
        {
            "metrics": {"vmin": [2, 3]},
            "sweep": {"input_v": [4.8, 5.2], "upper": [900, 1100], "lower": [900, 1100]},
        },
    )
    baseline = simulate(tmp_path, "transient")
    assert baseline["status"] == "pass" and len(baseline["cases"]) == 9
    assert baseline["extrema"]["vmin"][0] == pytest.approx(2.16, abs=0.001)
    criteria = json.loads((folder / "transient.json").read_bytes())
    criteria["metrics"]["vmin"][0] = 2.4
    (folder / "transient.json").write_text(json.dumps(criteria), encoding="utf-8")
    report = simulate(tmp_path, "transient")
    assert report["status"] == "fail" and not report["cases"][0]["issues"]
    assert baseline["source_sha256"] == report["source_sha256"]
    (folder / "transient.json").write_text('{"metrics":{"absent":[0,1]}}', encoding="utf8")
    assert simulate(tmp_path, "transient")["status"] == "fail"


def rc_limits() -> Limits:
    """定义单路低通模型的输出电压和半幅延迟。

    Returns:
        电压以伏计、延迟以秒计的仿真判据。
    """
    return Limits.model_validate(
        {
            "metrics": {"out_t50": [0.00006, 0.00008], "out_v": [3.29, 3.31]},
            "lowpass": {
                "out": {
                    "source": "TP1.1",
                    "output": "U1.1",
                    "resistor": "R1",
                    "capacitor": "C1",
                    "step_v": 3.3,
                }
            },
        }
    )


@pytest.fixture
def rc_sheet() -> dict:
    """提供一阶阻容测试网表。

    Returns:
        包含器件标称值和各引脚网络的独立字典。
    """
    return {
        "nets": {"IN": ["TP1.1", "R1.1"], "OUT": ["R1.2", "C1.1", "U1.1"], "GND": ["C1.2"]},
        "components": {
            "R1": {"symbol": "Device:R", "value": "1k"},
            "C1": {"symbol": "Device:C", "value": "100n"},
        },
    }


def test_lowpass_mapping(rc_sheet: dict) -> None:
    """确认错接电容或额外负载会阻止自动建模。

    Args:
        rc_sheet: 可注入故障的阻容网表。
    """
    limits = rc_limits()
    bad = limits.lowpass["out"].model_copy(update={"capacitor": "C2"})
    with pytest.raises(ValueError, match="网络连接"):
        lowpass_deck(rc_sheet, {"out": bad})
    rc_sheet["nets"]["OUT"].append("R2.1")
    with pytest.raises(ValueError, match="额外负载"):
        lowpass_deck(rc_sheet, limits.lowpass)


def test_invalid_sweep() -> None:
    """拒绝未知参数、重复参数和不受控的组合数量。"""
    with pytest.raises(ValueError, match="唯一"):
        parameterize(".param r=2\n.param R=3", {"r": 1})
    with pytest.raises(ValueError, match="64"):
        corners(Limits(metrics={"v": (0, 1)}, sweep={"r": list(range(65))}))
    with pytest.raises(ValueError, match="位号"):
        criteria = rc_limits()
        criteria.tolerances_pct = {"R99": 1}
        corners(criteria)


@SPICE
def test_rc_tolerance(tmp_path: Path, rc_sheet: dict) -> None:
    """核对公差角点的实算延迟。

    Args:
        tmp_path: 隔离的仿真目录。
        rc_sheet: 按网表导出结构组织的阻容测试数据。
    """
    initialize(tmp_path)
    sources(tmp_path)[0].write_text("(kicad_sch)", encoding="utf8")
    folder = tmp_path / "simulation"
    folder.mkdir()
    criteria = rc_limits()
    criteria.tolerances_pct = {"R1": 1, "C1": 5}
    write_json(folder / "inputs.json", criteria.model_dump(mode="json"))
    with patch("fabloom.adapters.kicad.backend.schematic_data", return_value=rc_sheet):
        result = simulate(tmp_path, "inputs")
    assert result["status"] == "pass", result
    assert len(result["cases"]) == 5
    nominal = result["measurements"]["out_t50"]
    assert nominal == pytest.approx(69.315e-6, rel=0.001)
    assert result["extrema"]["out_t50"] == pytest.approx(
        [nominal * 0.99 * 0.95, nominal * 1.01 * 1.05], rel=0.001
    )


def test_rc_sources(tmp_path: Path, rc_sheet: dict) -> None:
    """拒绝过期网表和缺少原生符号的自动提取请求。

    Args:
        tmp_path: 两种编辑器的临时产品目录。
        rc_sheet: 有效的低通支路网表。
    """
    for eda in ("kicad", "easyeda"):
        root = tmp_path / eda
        initialize(root, eda=eda, full=True)
        write_json(root / "simulation/filter.json", rc_limits().model_dump(mode="json"))
        sources(root)[0].write_text("changed", encoding="utf-8")
    with patch("fabloom.engineering.simulation.shutil.which", return_value="ngspice"):
        with pytest.raises(ValueError, match="原理图已变化"):
            simulate_circuit(tmp_path / "kicad", "filter", dict(rc_sheet, sha256="old"))
        result = simulate(tmp_path / "easyeda", "filter")
        assert result["status"] == "missing" and ".cir" in result["reason"]


@SPICE
def test_easyeda_rc(tmp_path: Path) -> None:
    """通过真实 Ngspice 检查 ENET、非数字端点、公差、属性歧义及失效输入。

    Args:
        tmp_path: 临时产品目录。
    """
    initialize(tmp_path, "demo", eda="easyeda", full=True)
    criteria = rc_limits()
    criteria.tolerances_pct = {"R1": 1, "C1": 5}
    (tmp_path / "spec.md").unlink()
    write_json(tmp_path / "simulation/filter.json", criteria.model_dump(mode="json"))
    page = {"project": "demo", "document": "top", "components": {}, "pins": {}}
    parts = {}
    for ref, attr, pins in [
        ("TP1", {}, {"1": "IN"}),
        ("U1", {}, {"1": "OUT"}),
        ("R1", {"Resistance": "1kΩ"}, {"A": "OUT", "B": "IN"}),
        ("C1", {"容值": "100nF"}, {"1": "GND", "2": "OUT"}),
    ]:
        code = f"C{len(parts) + 1}"
        page["components"][ref] = code
        page["pins"].update({f"{ref}.{number}": net for number, net in pins.items()})
        parts[ref] = {
            "props": {
                "Unique ID": ref,
                "Designator": ref,
                "Supplier Part": code,
                "Name": "display",
                **attr,
            },
            "pinInfoMap": {number: {"number": number, "net": net} for number, net in pins.items()},
        }
    write_json(tmp_path / "contracts/easyeda.json", page)
    path = sources(tmp_path)[0]
    data = {"version": "2.0.0", "components": parts}
    write_json(path, data)
    run = CliRunner().invoke(app, ["simulate", str(tmp_path), "filter"], catch_exceptions=False)
    assert run.exit_code == 0, run.output
    result = json.loads(run.stdout)
    assert len(result["cases"]) == 5
    assert result["measurements"]["out_t50"] == pytest.approx(69.315e-6, rel=0.001)
    assert result["extrema"]["out_t50"] == pytest.approx(
        [69.315e-6 * 0.99 * 0.95, 69.315e-6 * 1.01 * 1.05], rel=0.001
    )
    sheet = inspect_design(tmp_path)["schematic"]
    assert sheet["sha256"] == result["source_sha256"]
    with patch(
        "fabloom.adapters.easyeda.backend.EasyEdaBackend.read_rc_sheet", side_effect=AssertionError
    ):
        assert simulate_circuit(tmp_path, "filter", sheet) == result
    props = parts["R1"]["props"]
    props["阻值"] = "2kΩ"
    path.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="已变化"):
        simulate_circuit(tmp_path, "filter", sheet)
    assert simulate(tmp_path, "filter")["status"] == "missing"
    props.pop("Resistance")
    props["Name"] = props.pop("阻值")
    path.write_text(json.dumps(data), encoding="utf8")
    assert simulate(tmp_path, "filter")["status"] == "missing"
    props["Resistance"] = "100nF"
    path.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="标称值"):
        simulate(tmp_path, "filter")
    parts["R1"]["pinInfoMap"]["A"]["net"] = "GND"
    path.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="不一致"):
        simulate(tmp_path, "filter")
