"""用临时板图与故障注入验证改版、选型和实测证据。"""

import json
import os
import shutil
from pathlib import Path

import pytest

from fabloom.acceptance import Qualification, assess_product, evaluate, read_trials, record_trial
from fabloom.adapters.kicad.edit import edit_board
from fabloom.adapters.kicad.read import board_data
from fabloom.design.board import resolve_positions, revise_board
from fabloom.design.continuation import continue_project
from fabloom.design.easyeda_revision import Move, verify_moves
from fabloom.manufacturing import manufacture
from fabloom.models import Mechanical, Pin
from fabloom.models.pcb import BoardPlan
from fabloom.project.revision import design_revision
from fabloom.project.tasks import State, create_task, update_task
from fabloom.rules.pcb import bypass_distances, check_tracks
from fabloom.sourcing import compare_parts

CLI = shutil.which(os.getenv("KICAD_CLI", "kicad-cli"))


def test_trace_defects() -> None:
    """注入偏斜、直角、过细的电源线及错位、异网和缺失的去耦焊盘。"""
    pins = [
        Pin(pin=f"U1.{n}", net="VCC", voltage_v=3.3, role="power_trunk", bypass_pin=f"C{n}.1")
        for n in range(1, 5)
    ]
    centers = {f"U1.{n}": [[n, 0]] for n in range(1, 5)}
    centers.update({f"C{n}.1": [[n, 1]] for n in range(1, 5)})
    track = {
        "start": [10, 10],
        "end": [11, 10],
        "mid": [],
        "layer": ["F.Cu"],
        "net": "VCC",
        "width": [0.55],
    }
    board = {
        "pad_centers_mm": centers,
        "pads": dict.fromkeys(centers, "VCC"),
        "tracks": [track],
        "vias": [],
    }
    assert check_tracks(board, pins)["status"] == "pass"
    assert [row["status"] for row in bypass_distances(board, pins)] == ["pass"] * 4
    board["pad_centers_mm"]["C3.1"][0][0] += 4
    board["pads"]["C1.1"] = "GND"
    del board["pad_centers_mm"]["C2.1"]
    measured = {r["bypass_pin"]: r["status"] for r in bypass_distances(board, pins)}
    assert measured == {"C4.1": "pass", "C3.1": "fail", "C1.1": "fail", "C2.1": "missing"}
    track["width"] = [0.2]
    board["tracks"].extend(
        [
            dict(track, start=a, end=b, width=[0.55])
            for a, b in [([1, 1], [2, 1]), ([2, 1], [2, 2]), ([7, 7], [8, 9])]
        ]
    )
    issues = check_tracks(board, pins)["issues"]
    assert len(issues) == 3 and all(r["net"] == "VCC" and r["remediation"] for r in issues)
    assert {r["rule_id"] for r in issues} == {"PCB_TRACK_ANGLE", "PCB_TRACK_WIDTH"}


def test_track_rounding_and_pad_branches() -> None:
    """区分毫英寸取整和实质偏斜，保留盘外及异网盘处的直角报告。"""
    line = dict(net="N", layer=["F.Cu"], width=[0.16], mid=[])
    board = {
        "coordinate_step_mm": 0.00000254,
        "tracks": [
            dict(line, start=[0, 0], end=[1, 1.00000254]),
            dict(line, start=[1, 1.00000254], end=[2, 0.00000254]),
        ],
        "pad_centers_mm": {"R1.1": [[1, 1.002]]},
        "pads": {"R1.1": "N"},
        "vias": [],
    }
    assert not check_tracks(board, [])["issues"]
    board["pads"]["R1.1"] = "GND"
    assert len(check_tracks(board, [])["issues"]) == 1
    board["pads"]["R1.1"] = "N"
    board["pad_centers_mm"]["R1.1"] = [[1, 1.01]]
    board["tracks"].append(dict(line, start=[4, 4], end=[5, 5.001]))
    assert len(check_tracks(board, [])["issues"]) == 2


def test_plan_guards(product: Path) -> None:
    """检查定位循环、接错网络和越界位号。

    Args:
        product: 带板框与原生焊盘的目录。
    """
    board = board_data(product / "hardware/test.kicad_pcb")
    size = Mechanical.model_validate_json((product / "contracts/mechanical.json").read_bytes())
    for plan in (
        {"place": {"P1": {"relative_to": "P1", "at": [0, 0]}}},
        {"place": {"P1": {"at": [-1, 0]}}},
        {"traces": [{"net": "GND", "nodes": ["P1.1", "P2.1"]}]},
    ):
        with pytest.raises(ValueError):
            resolve_positions(BoardPlan.model_validate(plan), board, size)


def test_power_partition_guards() -> None:
    """阻止异网分区重叠、越界、无效轮廓和未按机械契约分区。"""
    outline = [(10, 0), (20, 0), (20, 10), (10, 10)]
    plan = {
        "create": True,
        "place": {"J1": {"at": [10, 5]}},
        "inner_planes": ["GND", "+3V3"],
        "power_partitions": {"+5V": outline},
    }
    for partitions in (
        {"GND": outline},
        {"+5V": outline, "+12V": outline},
        {"+5V": [(0, 0), (2, 2), (4, 4)]},
        {"+5V": [(0, 0), (2, 2), (0, 2), (2, 0)]},
    ):
        with pytest.raises(ValueError, match="分区"):
            BoardPlan.model_validate({**plan, "power_partitions": partitions})
    board = {
        "footprints": {"J1": {}},
        "pads": {"J1.1": "GND", "J1.2": "+3V3", "J1.3": "+5V"},
    }
    size = Mechanical(width_mm=20, height_mm=10, inner_planes=("GND", "+3V3"))
    spec = BoardPlan.model_validate(plan)
    with pytest.raises(ValueError, match="机械契约"):
        resolve_positions(spec, board, size)
    size.power_partitions = ["+5V"]
    size.width_mm = 19
    with pytest.raises(ValueError, match="超出板框"):
        resolve_positions(spec, board, size)
    with pytest.raises(ValueError, match="原生焊盘"):
        resolve_positions(spec, {**board, "pads": {"J1.1": "GND", "J1.2": "+3V3"}}, size)


KICAD_PYTHON = pytest.mark.skipif(
    not CLI
    or not Path(
        os.getenv("KICAD_PYTHON", str(Path(CLI or "kicad-cli").with_name("python.exe")))
    ).is_file(),
    reason="需要 KiCad 原生解释器",
)


@KICAD_PYTHON
def test_power_partition_roundtrip(tmp_path: Path) -> None:
    """验证三枚通孔在四层板保存重载后保留完整地和两块有效电源铜。

    Args:
        tmp_path: 用于保存独立原生板的临时目录。
    """
    path = tmp_path / "power.kicad_pcb"
    path.write_text(
        """(kicad_pcb (version 20240108) (generator "test")
        (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (36 "B.SilkS" user) (37 "F.SilkS" user)
            (38 "B.Mask" user) (39 "F.Mask" user) (44 "Edge.Cuts" user) (49 "F.Fab" user))
        (net 1 "GND") (net 2 "+3V3") (net 3 "+5V")
        (footprint "Test:Pin" (layer "F.Cu") (at 0 0)
            (property "Reference" "J1" (at 0 -2) (layer "F.SilkS"))
            (property "Value" "Pin" (at 0 2) (layer "F.Fab"))
            (pad "1" thru_hole circle (at 0 0) (size 1.6 1.6) (drill 0.8)
                (layers "*.Cu" "*.Mask") (net 1 "GND"))
            (pad "2" thru_hole circle (at -5 0) (size 1.6 1.6) (drill 0.8)
                (layers "*.Cu" "*.Mask") (net 2 "+3V3"))
            (pad "3" thru_hole circle (at 5 0) (size 1.6 1.6) (drill 0.8)
                (layers "*.Cu" "*.Mask") (net 3 "+5V"))))""",
        encoding="utf8",
    )
    spec = BoardPlan.model_validate(
        {
            "create": True,
            "place": {"J1": {"at": [10, 5]}},
            "inner_planes": ["GND", "+3V3"],
            "power_partitions": {"+5V": [[12, 0], [20, 0], [20, 10], [12, 10]]},
        }
    )
    size = Mechanical(width_mm=20, height_mm=10)
    positions = resolve_positions(spec, board_data(path), size)
    edit_board(
        path,
        dict(spec.model_dump(), origin=(100, 70), positions=positions, width=20, height=10),
    )
    saved = board_data(path, include_fills=True)
    assert saved["copper_layers"] == ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    fills = {(f["layer"], f["net"]): f["points"] for f in saved["filled_copper"]}
    assert set(fills) == {("In1.Cu", "GND"), ("In2.Cu", "+3V3"), ("In2.Cu", "+5V")}
    assert max(x for x, y in fills["In2.Cu", "+3V3"]) < 112
    assert min(x for x, y in fills["In2.Cu", "+5V"]) >= 112


@KICAD_PYTHON
def test_board_roundtrip(tmp_path: Path, product: Path) -> None:
    """验证局部改版重接走线并保留基线。

    Args:
        tmp_path: 改版计划与输出所在目录。
        product: 临时原生工程。
    """
    board = Path("hardware/test.kicad_pcb")
    before = board_data(product / board)
    plan = tmp_path / "move.json"
    plan.write_text('{"place":{"P1":{"at":[5,5]}}}', encoding="utf8")
    target = tmp_path / "moved"
    result = revise_board(product, plan, target)
    assert result["status"] == "manual_review"
    after = board_data(target / board)
    assert after["footprints"]["P1"]["board_mm"] == [5, 5]
    assert after["footprints"]["P2"] == before["footprints"]["P2"]
    assert before == board_data(product / board)
    assert (
        json.loads((target / "audit/revision/attempt-1.json").read_bytes())["edit"]["reconnected"]
        == 1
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
def test_alternatives(product: Path, options: dict) -> None:
    """验证低价、封装差异、缺货和缺价对排序的影响。

    Args:
        product: 临时原生工程。
        options: 两个候选的独立报价。
    """
    path = product / "options.json"
    options["candidates"]["C20"]["footprint"] = "Test:Other"
    offer = options["candidates"]["C10"]["offer"]
    path.write_text(json.dumps(options), encoding="utf8")
    result = compare_parts(product, path, 100)
    assert result["ranking"] == ["C10", "baseline"]
    assert result["alternatives"]["C20"]["status"] == "manual_review"
    for changes in ({"stock": 1}, {"stock": 1000, "tiers": {}}):
        offer.update(changes)
        path.write_text(json.dumps(options), encoding="utf8")
        assert compare_parts(product, path, 100)["ranking"] == ["baseline"]


def test_trial_history(tmp_path: Path, qualification: Path) -> None:
    """只在临时目录模拟缺项、实测失败、复测、过期和附件被改写。

    Args:
        tmp_path: 隔离的虚拟样品和附件目录。
        qualification: 实测判据目录。
    """
    root = qualification
    (root / "product.json").write_text(json.dumps({"name": "fixture", "pending": ["旧待办"]}))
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
    create_task(root, "verify", "确认复测")
    update_task(root, "verify", State.DONE, note="复测已通过")
    assert continue_project(root)["trials"] == {"current": [second["record"]], "stale": []}
    (root / "spec.md").write_text("下一版", encoding="utf8")
    assert set(continue_project(root)["trials"]["stale"]) == set(records)
    with pytest.raises(ValueError, match="过期"):
        record_trial(root, report)
    (root / "audit/trials" / first["record"] / "files/meter.txt").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="证据"):
        read_trials(root)


@pytest.mark.skipif(not CLI, reason="需要 KiCad 原生制造资料")
def test_trial_approval(product: Path, qualification: Path, tmp_path: Path) -> None:
    """用隔离测量记录验证复测签认仅适用于当前工程版本。

    Args:
        product: 可生成制造资料的临时工程。
        qualification: 实测判据目录。
        tmp_path: 存放模拟测量及附件的目录。
    """
    plan = product / "qualification.json"
    shutil.copyfile(qualification / "qualification.json", plan)
    manufacture(product, product / "production")
    rules = Qualification.model_validate_json(plan.read_bytes())
    report = tmp_path / "input.json"
    (tmp_path / "input.txt").write_text("自动化测试数据", encoding="utf8")
    sample = {
        "revision": design_revision(product),
        "lot": "test",
        "sample": "fixture",
        "operator": "测试夹具",
        "measured_at": "2025-01-01T00:00:00Z",
        "conditions": "签认流程验证",
        "values": {name: rule.minimum for name, rule in rules.checks.items()},
        "evidence": ["input.txt"],
        "review": "人工复核状态测试",
        "approved": False,
    }
    report.write_text(json.dumps(sample), encoding="utf8")
    first = record_trial(product, report)
    pending = assess_product(product)
    assert pending["status"] == "manual_review" and not pending["reviewed_checks"]
    assert pending["checks"]["schematic_layout"]["status"] == "manual_review"
    sample.update(
        approved=True,
        previous=first["record"],
        measured_at="2025-01-02T00:00:00Z",
        correction="复测并签认",
    )
    report.write_text(json.dumps(sample), encoding="utf8")
    record_trial(product, report)
    approved = assess_product(product)
    assert approved["status"] == "pass"
    assert "schematic_layout" in approved["reviewed_checks"]
    assert approved["checks"]["schematic_layout"] == pending["checks"]["schematic_layout"]
    (product / "spec.md").write_text("下一版", encoding="utf8")
    changed = assess_product(product)
    assert changed["stale"] and not changed["reviewed_checks"]
    assert changed["status"] == "missing"
