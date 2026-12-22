"""验证单页组合、受限位置搜索和离线验收报告的输入边界。"""

import json
import os
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from fabloom.cli import app
from fabloom.design.board import choose_positions
from fabloom.design.modules import Composition
from fabloom.manufacturing import manufacture
from fabloom.models import Mechanical
from fabloom.models.pcb import BoardPlan
from fabloom.models.schematic import Zone
from fabloom.reporting import report
from fabloom.verification import inputs, review_design

KICAD = pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad"
)


def test_compose(tmp_path: Path, drawing: dict) -> None:
    """复制两组端点，保留公共地并拒绝位号和网络歧义。

    Args:
        drawing: 含局部网络的绘图计划。
        tmp_path: 组合绘图计划暂存目录。
    """
    block = drawing
    block["parts"][0]["fields"] = {"Reference": [10, 12]}
    block["wires"].append(["P1.2", [15, 20], "P2.2"])
    block["nets"]["GND"] = ["P1.2", "P2.2"]
    block["notes"] = [{"text": "测试", "at": [10, 15]}]
    refs = {part["reference"]: part["reference"] for part in block["parts"]}
    nets = {name: name for name in block["nets"]}
    second = {
        "block": "pair",
        "offset": [0, 101.6],
        "refs": {name: name + "0" for name in refs},
        "nets": {name: name + "_2" if name.startswith("/") else name for name in nets},
    }
    data = {
        "blocks": {"pair": block},
        "instances": [{"block": "pair", "refs": refs, "nets": nets}, second],
    }
    plan = tmp_path / "drawing.json"
    plan.write_text(json.dumps(data), encoding="utf8")
    result = CliRunner().invoke(app, ["compose", str(plan)])
    assert result.exit_code == 0, result.output
    drawing = json.loads(result.stdout)["drawing"]
    assert len(drawing["parts"]) == 4 and len(drawing["nets"]["GND"]) == 4
    assert drawing["labels"]["LINK_2"] == [[50.8, 152.4]]
    assert drawing["parts"][2]["fields"]["Reference"] == [10, 113.6]
    assert drawing["wires"][3] == ["P10.2", [15, 121.6], "P20.2"]
    assert drawing["notes"][1]["at"] == [10, 116.6]
    framed = Composition.model_validate(data)
    framed.instances[0].frame = framed.instances[1].frame = True
    framed.blocks["pair"].wires[0].insert(1, (155.0, 20.0))
    framed.zones = [Zone(name="pair_2", title="预留", bounds=(180, 10, 200, 30))]
    expanded = framed.expand()
    assert [zone.name for zone in expanded.zones] == ["pair", "pair_3", "pair_2"]
    assert expanded.zones[0].bounds[2] == 165.0
    invalid = Composition.model_validate(data)
    invalid.instances[1].refs["P1"] = "P1"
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
    """以两枚焊盘核对候选位置、越界、锚点与组合上限。"""
    board = {
        "footprints": {"P1": {"at": [0, 0]}, "P2": {"at": [0, 0]}},
        "pads": {"P1.1": "X", "P2.1": "X"},
        "pad_centers_mm": {"P1.1": [[0, 0]], "P2.1": [[0, 0]]},
        "tracks": [],
        "zones": [],
        "vias": [],
        "mechanical": None,
    }
    size = Mechanical.model_validate(
        {"width_mm": 20, "height_mm": 10, "anchors": {"P1": {"x_mm": 2.5, "y_mm": 5}}}
    )
    plan = BoardPlan.model_validate(
        {
            "create": True,
            "place": {"P1": {"at": [2.5, 5]}, "P2": {"at": [6, 0], "relative_to": "P1"}},
            "traces": [{"net": "X", "nodes": ["P1.1", "P2.1"]}],
        }
    )
    original, detail = choose_positions(plan, board, size)
    assert detail == {}
    plan.place["P1"].alternatives = [(4, 5)]
    plan.place["P2"].at = (6, 2)
    plan.place["P2"].alternatives = [(6, 0), (30, 0), (0, 0)]
    best, detail = choose_positions(plan, board, size)
    assert detail["combinations"] == 8 and best == original
    assert plan.place["P2"].at == (6, 2)
    plan.place["P1"].at = (4, 5)
    with pytest.raises(ValueError, match="固定锚点"):
        choose_positions(plan, board, size)
    plan.place["P1"].at = (2.5, 5)
    plan.place["P2"].alternatives = [(x, 0) for x in range(128)]
    with pytest.raises(ValueError, match="256"):
        choose_positions(plan, board, size)


@KICAD
def test_report_and_revision(tmp_path: Path, product: Path, qualification: Path) -> None:
    """验证报告使用实际器件坐标，契约变化后隐藏过期装配清单。

    Args:
        tmp_path: 独立报告目录。
        product: 临时原生工程。
        qualification: 实测判据所在目录。
    """
    root = product
    shutil.copyfile(qualification / "qualification.json", root / "qualification.json")
    manufacture(root, root / "production")
    output = tmp_path / "review.html"
    result = CliRunner().invoke(app, ["report", str(root), str(output)])
    assert result.exit_code == 2 and json.loads(result.stdout)["assembly_count"] == 2
    with pytest.raises(FileExistsError):
        report.review_report(root, output)
    with pytest.raises(ValueError, match="验收输入"):
        report.review_report(root, root / "production/file.html")
    mechanical = root / "contracts/mechanical.json"
    context = inputs.get_project_context(root)
    size = json.loads(mechanical.read_bytes())
    size["width_mm"] += 1
    mechanical.write_text(json.dumps(size), encoding="utf8")
    with patch.object(
        inputs, "get_project_context", side_effect=[context, inputs.get_project_context(root)]
    ):
        with pytest.raises(ValueError, match="复核期间"):
            review_design(root)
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
