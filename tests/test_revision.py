"""用实际双层板及隔离故障样例验证改版、选型和实测证据。"""

import json
import os
import shutil
from pathlib import Path

import pytest

from fabloom.acceptance import (
    Qualification,
    assess_product,
    design_revision,
    evaluate,
    read_trials,
    record_trial,
)
from fabloom.adapters.kicad.read import board_data
from fabloom.board import BoardPlan, resolve_positions, revise_board
from fabloom.checks import Mechanical, PinMap, bypass_distances, check_tracks
from fabloom.easyeda_revision import Move, verify_moves
from fabloom.sourcing import compare_parts

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
INDICATOR = EXAMPLES / "indicator"
CLIMATE = EXAMPLES / "climate"
CLI = shutil.which(os.getenv("KICAD_CLI", "kicad-cli"))


def test_trace_defects() -> None:
    """注入偏斜、直角、过细的电源线及错位、异网和缺失的去耦焊盘。"""
    board = board_data(CLIMATE / "hardware/climate.kicad_pcb")
    pins = PinMap.model_validate_json((CLIMATE / "contracts/pinmap.json").read_bytes()).pins
    assert check_tracks(board, pins)["status"] == "pass"
    assert [row["status"] for row in bypass_distances(board, pins)] == ["pass"] * 4
    board["pad_centers_mm"]["C6.1"][0][0] += 4
    board["pads"]["C1.1"] = "GND"
    del board["pad_centers_mm"]["C2.1"]
    measured = {r["bypass_pin"]: r["status"] for r in bypass_distances(board, pins)}
    assert measured == {"C4.1": "pass", "C6.1": "fail", "C1.1": "fail", "C2.1": "missing"}
    # 从原生板重新读取端点，避免去耦故障引入额外的悬空转角。
    board = board_data(CLIMATE / "hardware/climate.kicad_pcb")
    track = next(t for t in board["tracks"] if t["net"] == "/VBUS")
    track["width"] = [0.2]
    board["tracks"].extend(
        [
            dict(track, start=a, end=b, width=[0.55])
            for a, b in [([1, 1], [2, 1]), ([2, 1], [2, 2]), ([7, 7], [8, 9])]
        ]
    )
    issues = check_tracks(board, pins)["issues"]
    assert len(issues) == 3 and all(r["net"] == "/VBUS" and r["remediation"] for r in issues)
    assert {r["rule_id"] for r in issues} == {"PCB_TRACK_ANGLE", "PCB_TRACK_WIDTH"}


def test_plan_guards() -> None:
    """核对定位循环、接错网络和越界位号均在写入前被拒绝。"""
    board = board_data(INDICATOR / "hardware/indicator.kicad_pcb")
    size = Mechanical.model_validate_json((INDICATOR / "contracts/mechanical.json").read_bytes())
    for plan in (
        {"place": {"R1": {"relative_to": "R1", "at": [0, 0]}}},
        {"place": {"R1": {"at": [-1, 0]}}},
        {"traces": [{"net": "GND", "nodes": ["R1.1", "TP3.1"]}]},
    ):
        with pytest.raises(ValueError):
            resolve_positions(BoardPlan.model_validate(plan), board, size)


@pytest.mark.skipif(
    not CLI
    or not Path(
        os.getenv("KICAD_PYTHON", str(Path(CLI or "kicad-cli").with_name("python.exe")))
    ).is_file(),
    reason="需要 KiCad 原生解释器",
)
def test_board_roundtrip(tmp_path: Path) -> None:
    """确保局部改版原点取板框中心线，旧工程和无关器件保持原位。

    Args:
        tmp_path: 隔离原生工程的临时目录。
    """
    root = shutil.copytree(
        INDICATOR, tmp_path / "base", ignore=shutil.ignore_patterns("audit", "production")
    )
    blank = INDICATOR / "audit/snapshots/20261214T153202Z-7b6e5604/hardware"
    shutil.copytree(blank, root / "hardware", dirs_exist_ok=True)
    placed = tmp_path / "placed"
    creation = revise_board(root, EXAMPLES / "indicator-board.json", placed)
    assert creation["status"] == "manual_review"
    assert (placed / "hardware/indicator.kicad_pro").read_bytes() == (
        blank / "indicator.kicad_pro"
    ).read_bytes()
    root = placed
    before = board_data(root / "hardware/indicator.kicad_pcb")
    target = tmp_path / "moved"
    result = revise_board(root, EXAMPLES / "indicator-move.json", target)
    assert result["status"] == "manual_review"
    after = board_data(target / "hardware/indicator.kicad_pcb")
    assert after["footprints"]["R1"]["board_mm"] == [9, 5.5]
    assert after["footprints"]["R2"]["board_mm"] == [9, 11.5]
    assert after["footprints"]["D1"] == before["footprints"]["D1"]
    assert before == board_data(root / "hardware/indicator.kicad_pcb")
    assert (
        json.loads((target / "audit/revision/attempt-1.json").read_bytes())["edit"]["reconnected"]
        == 4
    )


def test_native_text_binding() -> None:
    """图元编号相同但文字或坐标不符时拒绝写入及验收。"""
    moves = {"abc": Move(text="LED", before=(1, 2), after=(3, 4))}
    actual = {"abc": {"text": "LED", "x": 1, "y": 2}}
    verify_moves(actual, moves, False)
    with pytest.raises(ValueError, match="abc"):
        verify_moves(actual, moves, True)
    with pytest.raises(ValueError, match="abc"):
        verify_moves({}, moves, False)


@pytest.mark.skipif(not CLI, reason="需要 KiCad 网表导出")
def test_alternatives(tmp_path: Path) -> None:
    """比较候选的价格、工艺差异、备料取整、缺价和库存不足。

    Args:
        tmp_path: 独立报价文件目录。
    """
    path = CLIMATE / "alternatives.json"
    comparison = compare_parts(CLIMATE, path, 1000, "3")
    assert comparison["alternatives"]["C2848306"]["batch_saving"] == "-192.8000"
    assert comparison["alternatives"]["C23380830"]["status"] == "manual_review"
    assert comparison["ranking"] == ["baseline", "C2848306"]
    assert compare_parts(CLIMATE, path)["recommendation"] is None
    data = json.loads(path.read_bytes())
    quote = tmp_path / "alt.json"
    data["candidates"]["C2848306"]["offer"]["stock"] = 5
    quote.write_text(json.dumps(data), encoding="utf8")
    result = compare_parts(CLIMATE, quote, 5, "0", "1")
    assert result["alternatives"]["C2848306"]["cost"]["issues"] == ["C2848306 短缺 1 件"]
    assert result["ranking"] == ["baseline"]
    data["currency"] = "CNY"
    quote.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="币种"):
        compare_parts(CLIMATE, quote)


@pytest.mark.skipif(not CLI or not shutil.which("ngspice"), reason="需要 KiCad 和 Ngspice")
def test_climate_trial_approval(tmp_path: Path) -> None:
    """在隔离副本检查协议和图面只有经本版本实测签认才能通过。

    Args:
        tmp_path: 临时测试夹具目录，所有模拟数据只写在该目录内。
    """
    root = shutil.copytree(
        CLIMATE, tmp_path / "fixture", ignore=shutil.ignore_patterns("audit", "datasheets")
    )
    plan = Qualification.model_validate_json((root / "qualification.json").read_bytes())
    report = tmp_path / "fixture.json"
    (tmp_path / "fixture.txt").write_text("自动化测试夹具", encoding="utf8")
    sample = {
        "revision": design_revision(root),
        "lot": "test",
        "sample": "fixture",
        "operator": "自动化用例",
        "measured_at": "2025-01-01T00:00:00Z",
        "conditions": "隔离副本的签认状态测试",
        "values": {name: rule.minimum for name, rule in plan.checks.items()},
        "evidence": ["fixture.txt"],
        "review": "测试协议和图面待核状态",
        "approved": False,
    }
    report.write_text(json.dumps(sample), encoding="utf8")
    previous = record_trial(root, report)
    assert assess_product(root)["status"] == "manual_review"
    sample.update(
        approved=True,
        previous=previous["record"],
        measured_at="2025-01-02T00:00:00Z",
        correction="隔离测试中切换协议和图面复核状态",
    )
    report.write_text(json.dumps(sample), encoding="utf8")
    record_trial(root, report)
    result = assess_product(root)
    assert result["checks"]["contracts"]["status"] == "manual_review"
    assert result["status"] == "pass"


def test_trial_history(tmp_path: Path) -> None:
    """只在临时目录模拟缺项、实测失败、复测、过期和附件被改写。

    Args:
        tmp_path: 隔离的虚拟样品和附件目录。
    """
    root = tmp_path / "product"
    root.mkdir()
    shutil.copyfile(INDICATOR / "qualification.json", root / "qualification.json")
    revision = design_revision(root)
    report = tmp_path / "report.json"
    (tmp_path / "meter.txt").write_text("测试夹具数据", encoding="utf8")
    sample = {
        "lot": "test",
        "sample": "fixture",
        "revision": revision,
        "operator": "测试夹具",
        "measured_at": "2025-01-01T00:00:00Z",
        "values": {"a_ma": 4.0},
        "conditions": "故障注入",
        "evidence": ["meter.txt"],
        "review": "隔离测试",
        "approved": True,
    }
    report.write_text(json.dumps(sample), encoding="utf8")
    first = record_trial(root, report)
    assert first["status"] == "fail" and first["missing"]
    assert record_trial(root, report) == first
    sample.update(
        values={"assembled": 1, "off": 1, "a_ma": 1.5, "b_ma": 1.5},
        measured_at="2025-01-02T00:00:00Z",
    )
    report.write_text(json.dumps(sample), encoding="utf8")
    with pytest.raises(ValueError, match="复测"):
        record_trial(root, report)
    sample.update(previous=first["record"], correction="更换夹具")
    report.write_text(json.dumps({**sample, "sample": "other"}), encoding="utf8")
    with pytest.raises(ValueError, match="样品"):
        record_trial(root, report)
    report.write_text(json.dumps(sample), encoding="utf8")
    second = record_trial(root, report)
    assert second["status"] == "pass"
    records = read_trials(root)
    plan = Qualification.model_validate_json((root / "qualification.json").read_bytes())
    assert len(records) == 2 and evaluate(plan, records[first["record"]])["status"] == "fail"
    (root / "spec.md").write_text("下一版", encoding="utf8")
    with pytest.raises(ValueError, match="过期"):
        record_trial(root, report)
    (root / "audit/trials" / first["record"] / "files/meter.txt").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="证据"):
        read_trials(root)
