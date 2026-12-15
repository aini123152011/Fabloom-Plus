"""验证单页组合、受限位置搜索和离线验收报告的输入边界。"""

import json
import os
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from fabloom import checks, report
from fabloom.adapters.kicad.read import board_data
from fabloom.board import BoardPlan, choose_positions
from fabloom.cli import app
from fabloom.modules import Composition

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
KICAD = pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad"
)


def test_compose(tmp_path: Path) -> None:
    """复制两组指示电路，保留公共地并拒绝位号和网络歧义。

    Args:
        tmp_path: 组合绘图计划暂存目录。
    """
    block = json.loads((EXAMPLES / "indicator.json").read_bytes())
    refs = {part["reference"]: part["reference"] for part in block["parts"]}
    nets = {name: name for name in block["nets"]}
    second = {
        "block": "indicator",
        "offset": [0, 101.6],
        "refs": {name: name + "0" for name in refs},
        "nets": {name: name + "_2" if name.startswith("/") else name for name in nets},
    }
    data = {
        "blocks": {"indicator": block},
        "instances": [{"block": "indicator", "refs": refs, "nets": nets}, second],
    }
    plan = tmp_path / "drawing.json"
    plan.write_text(json.dumps(data), encoding="utf8")
    result = CliRunner().invoke(app, ["compose", str(plan)])
    assert result.exit_code == 0, result.output
    drawing = json.loads(result.stdout)["drawing"]
    assert len(drawing["parts"]) == 18 and len(drawing["nets"]["GND"]) == 6
    assert drawing["labels"]["IN_A_2"] == [[64.77, 151.13]]
    assert drawing["parts"][9]["fields"]["Reference"] == [53.34, 140.97]
    assert drawing["wires"][7] == ["TP10.1", [64.77, 151.13], "R10.1"]
    assert drawing["notes"][3]["at"] == [48.26, 124.46]
    invalid = Composition.model_validate(data)
    invalid.instances[1].refs["R1"] = "R1"
    with pytest.raises(ValueError, match="位号重复"):
        invalid.expand()
    invalid = Composition.model_validate(data)
    invalid.instances[1].nets["GND"] = "/OTHER"
    with pytest.raises(ValueError, match="重命名"):
        invalid.expand()
    del invalid.instances[1].nets["GND"]
    with pytest.raises(ValueError, match="全部网络"):
        invalid.expand()
    block["wires"][0][0] = "TP9.1"
    with pytest.raises(ValueError, match="缺少接线"):
        Composition.model_validate(data)


def test_placement_search() -> None:
    """从已保存的空板读取焊盘，核对旋转、越界、锚点与组合上限。"""
    product = EXAMPLES / "indicator"
    source = product / "audit/snapshots/20261214T153202Z-7b6e5604/hardware/indicator.kicad_pcb"
    board = board_data(source)
    size = checks.Mechanical.model_validate_json(
        (product / "contracts/mechanical.json").read_bytes()
    )
    plan = BoardPlan.model_validate_json((EXAMPLES / "indicator-board.json").read_bytes())
    original, detail = choose_positions(plan, board, size)
    assert detail == {}
    plan.place["TP1"].alternatives = [(4, 5)]
    plan.place["D1"].at = (6, 2)
    plan.place["D1"].alternatives = [(6, 0), (30, 0), (0, 0)]
    best, detail = choose_positions(plan, board, size)
    assert detail["combinations"] == 8 and best == original
    assert plan.place["D1"].at == (6, 2)
    plan.place["TP1"].at = (4, 5)
    with pytest.raises(ValueError, match="固定锚点"):
        choose_positions(plan, board, size)
    plan.place["TP1"].at = (2.5, 5)
    plan.place["D1"].alternatives = [(x, 0) for x in range(128)]
    with pytest.raises(ValueError, match="256"):
        choose_positions(plan, board, size)


@KICAD
def test_report_and_revision(tmp_path: Path) -> None:
    """验证报告使用实际器件坐标，契约变化后隐藏过期装配清单。

    Args:
        tmp_path: 隔离的参考工程和报告目录。
    """
    root = tmp_path / "indicator"
    shutil.copytree(EXAMPLES / "indicator", root)
    output = tmp_path / "review.html"
    result = CliRunner().invoke(app, ["report", str(root), str(output)])
    assert result.exit_code == 2 and json.loads(result.stdout)["assembly_count"] == 4
    with pytest.raises(FileExistsError):
        report.review_report(root, output)
    with pytest.raises(ValueError, match="验收输入"):
        report.review_report(root, root / "production/file.html")
    mechanical = root / "contracts/mechanical.json"
    context = checks.get_project_context(root)
    size = json.loads(mechanical.read_bytes())
    size["width_mm"] += 1
    mechanical.write_text(json.dumps(size), encoding="utf8")
    with patch.object(
        checks, "get_project_context", side_effect=[context, checks.get_project_context(root)]
    ):
        with pytest.raises(ValueError, match="复核期间"):
            checks.review_design(root)
    rejected = report.review_report(root, tmp_path / "changed.html")
    assert rejected["status"] == "fail" and rejected["assembly_count"] == 0


def test_report_escaping(tmp_path: Path) -> None:
    """工程文本中的结束标签须保留为离线报告数据。

    Args:
        tmp_path: 报告输出位置。
    """
    assessment = {
        "checks": {"production": {"status": "missing"}},
        "status": "missing",
        "revision": "abc",
        "missing": [],
    }
    name = "</script><script>alert(1)</script>"
    with (
        patch.object(report, "assessment_details", return_value=(assessment, {"product": name})),
        patch.object(report, "design_revision", return_value="abc"),
    ):
        path = tmp_path / "test.html"
        report.review_report(tmp_path, path)
        html = path.read_text(encoding="utf8")
        assert name not in html and r"\u003c/script>" in html
