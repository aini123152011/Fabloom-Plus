"""用手册原件、隔离工程和故障输入验证手册约束的完整调用路径。"""

import json
import os
import shutil
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from typer.testing import CliRunner

from fabloom.acceptance import design_revision
from fabloom.checks import check_constraints, check_layout, validate_contracts
from fabloom.cli import app
from fabloom.datasheets import Citation, fetch_datasheet, pdf_path, search_datasheets
from fabloom.electrical import Electrical, Report, check_electrical
from fabloom.production import release_inputs
from fabloom.project import initialize
from fabloom.routing import Routing, check_routing
from fabloom.simulation import Limits, corners, parameterize, simulate

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
CLIMATE = EXAMPLES / "climate"
DEMO = EXAMPLES / "constraints"
KICAD = pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad"
)
SPICE = pytest.mark.skipif(not shutil.which("ngspice"), reason="需要 Ngspice")


def test_pdf_search_and_import(tmp_path: Path) -> None:
    """验证原厂文本检索、物理页码、独占下载与目录边界。

    Args:
        tmp_path: 临时产品目录。
    """
    initialize(tmp_path)
    source = "https://example.org/sensor.pdf"
    response = httpx.Response(
        200,
        content=(CLIMATE / "datasheets/C2909890.pdf").read_bytes(),
        request=httpx.Request("GET", source),
    )
    with patch("fabloom.datasheets.httpx.stream") as request:
        request.return_value.__enter__.return_value = response
        imported = fetch_datasheet(tmp_path, source, "sensor.pdf")
        with pytest.raises(FileExistsError):
            fetch_datasheet(tmp_path, source, "sensor.pdf")
    result = CliRunner().invoke(
        app, ["datasheet", str(tmp_path), "supply voltage", "--page", "9", "--limit", "1"]
    )
    assert result.exit_code == 0, result.output
    match = json.loads(result.stdout)["matches"][0]
    assert match["page"] == 9 and match["sha256"] == imported["sha256"]
    assert "3.6 V" in match["quantities"]
    assert search_datasheets(tmp_path, "不存在", page=9)["status"] == "missing"
    assert check_constraints(tmp_path)["status"] == "missing"
    for name in ("../sensor.pdf", "C:\\sensor.pdf", "sensor.pdf:stream.pdf", "other.txt"):
        with pytest.raises(ValueError):
            pdf_path(tmp_path, name)


@KICAD
def test_native_constraints(tmp_path: Path) -> None:
    """逐项核对示例引用、偏置实值、热耗散、板线和旧版签认失效。

    Args:
        tmp_path: 独立复制的 Climate C3 工程。
    """
    shutil.copytree(CLIMATE, tmp_path, dirs_exist_ok=True)
    assert "constraints" not in validate_contracts(tmp_path)
    shutil.copytree(DEMO, tmp_path, dirs_exist_ok=True)
    result = check_constraints(tmp_path)
    assert result["status"] == "manual_review", result["issues"]
    assert not result["missing"]
    rows = {(r["kind"], r["target"]): r for r in result["results"]}
    assert rows["pinmux", "U2.3"]["net"] == "/SCL"
    assert rows["bias", "U3.1"]["rise_ns"] == pytest.approx(855.77, abs=0.01)
    assert rows["regulator", "U1"]["peak_w"] == pytest.approx(0.85)
    assert rows["clamp", "U1.1"]["margin_v"] == pytest.approx(-5.1)
    assert rows["power", "/VBUS"]["width_mm"] == 0.51
    assert rows["pdn", "+3V3"]["droop_mv"] == 62
    assert check_layout(tmp_path)["constraints"]["status"] == "manual_review"
    before = design_revision(tmp_path), release_inputs(tmp_path)
    manual = tmp_path / "datasheets/C82044.pdf"
    manual.write_bytes(manual.read_bytes() + b"\n")
    assert design_revision(tmp_path) != before[0]
    assert release_inputs(tmp_path) != before[1]
    changed = validate_contracts(tmp_path)
    assert changed["status"] == "fail" and "摘要" in str(changed["issues"])
    manual.unlink()
    assert check_constraints(tmp_path, "electrical")["status"] == "missing"


def test_mismatch_and_boot() -> None:
    """方向错误、功能冲突、保留脚、启动电阻及边界漂移必须分别定位。"""
    config = json.loads((DEMO / "contracts/constraints.json").read_bytes())
    spec = Electrical.model_validate(config["electrical"])
    spec.pinmux["U2.3"].resources["scl"] = "I2C0.SDA"
    spec.pinmux["U2.8"].boot = "down"
    spec.pinmux["U2.7"].reserved = True
    spec.pinmux["U3.1"].functions = {"other": "in"}
    spec.pinmux["U3.2"].functions["sensor_clock"] = "out"
    spec.supplies[0].allowed_v = (2.5, 4.9)
    spec.ratings[0].utilization = 0.9
    spec.clamps[0].typical = False
    spec.regulators[0].ambient_c = 140
    pins = json.loads((DEMO / "contracts/pinmap.json").read_bytes())["pins"]
    sheet: dict = {"nets": {}, "functions": {}, "components": {}}
    for item in pins:
        sheet["nets"].setdefault(item["net"], []).append(item["pin"])
    for pin, cap in spec.pinmux.items():
        sheet["functions"][pin] = cap.symbol
    sheet["nets"]["/VBUS"].append("D1.1")
    sheet["nets"]["/SDA"].append("R7.1")
    sheet["nets"]["+3V3"].append("R7.2")
    sheet["components"]["R7"] = {"value": "22k", "symbol": "Device:R"}
    report = Report(citations=config["citations"])
    check_electrical(spec, pins, sheet, report)
    for message in (
        "冲突",
        "启动偏置",
        "保留",
        "不支持 sensor_data",
        "方向",
        "未在 vin",
        "供电范围",
        "降额",
        "钳位",
        "结温",
        "上升时间",
        "R8 未正确",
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
    folder = shutil.copytree(DEMO / "simulation", tmp_path / "simulation")
    baseline = simulate(tmp_path, "transient")
    assert baseline["status"] == "pass" and len(baseline["cases"]) == 9
    assert baseline["extrema"]["vmin"][0] == pytest.approx(3.14, abs=0.001)
    criteria = json.loads((folder / "transient.json").read_bytes())
    criteria["metrics"]["vmin"][0] = 3.2
    (folder / "transient.json").write_text(json.dumps(criteria), encoding="utf-8")
    report = simulate(tmp_path, "transient")
    assert report["status"] == "fail" and not report["cases"][0]["issues"]
    assert baseline["source_sha256"] == report["source_sha256"]


def test_invalid_sweep() -> None:
    """拒绝未知参数、重复参数和不受控的组合数量。"""
    with pytest.raises(ValueError, match="唯一"):
        parameterize(".param r=2\n.param R=3", {"r": 1})
    with pytest.raises(ValueError, match="64"):
        corners(Limits(metrics={"v": (0, 1)}, sweep={"r": list(range(65))}))
    with pytest.raises(ValueError, match="位号"):
        criteria = Limits.model_validate_json(
            (EXAMPLES / "sampler/simulation/inputs.json").read_bytes()
        )
        criteria.tolerances_pct = {"R99": 1}
        corners(criteria)


@KICAD
@SPICE
def test_rc_tolerance(tmp_path: Path) -> None:
    """原生网表 RC 角点应在标称延迟两侧，阻容偏差相乘。

    Args:
        tmp_path: 隔离的四层采样板。
    """
    shutil.copytree(EXAMPLES / "sampler", tmp_path, dirs_exist_ok=True)
    path = tmp_path / "simulation/inputs.json"
    criteria = json.loads(path.read_bytes())
    criteria["tolerances_pct"] = {"R1": 1, "C1": 5}
    path.write_text(json.dumps(criteria), encoding="utf-8")
    result = simulate(tmp_path, "inputs")
    assert result["status"] == "pass", result
    assert len(result["cases"]) == 5
    nominal = result["measurements"]["a0_t50"]
    assert result["extrema"]["a0_t50"] == pytest.approx(
        [nominal * 0.99 * 0.95, nominal * 1.01 * 1.05], rel=0.001
    )
