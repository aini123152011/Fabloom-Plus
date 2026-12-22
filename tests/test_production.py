"""检查制造层、过孔、采购与实测输入。"""

import csv
import json
import os
import shutil
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest

from fabloom.acceptance import prepare_trial, record_trial
from fabloom.core import digest
from fabloom.design.easyeda_revision import Revision, verify_via
from fabloom.manufacturing import check_layers, fabrication_layers, manufacture, verify_release
from fabloom.manufacturing.stencil import check_stencil
from fabloom.models import Mechanical
from fabloom.project.revision import design_revision
from fabloom.rules.mechanical import plane_issues
from fabloom.sourcing import compare_parts

KICAD = pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad 原生网表导出"
)


def test_split_supply_requires_declared_filled_zones() -> None:
    """接受显式声明的分区，同时阻止漏铺、错层和参考地切割。"""
    planes = ("GND", "+3V3")
    copper = [
        {"layers": ["In1.Cu"], "net": "GND", "filled": True},
        {"layers": ["In2.Cu"], "net": "+3V3", "filled": True},
        {"layers": ["In2.Cu"], "net": "+5V", "filled": True},
    ]
    board = {
        "copper_layers": ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"],
        "zones": copper,
        "tracks": [],
    }
    assert plane_issues(board, planes)
    assert not plane_issues(board, planes, ("+5V",))
    for change in ({"filled": False}, {"layers": ["In1.Cu"]}, {"net": "+3V3"}):
        altered = [*copper[:2], {**copper[2], **change}]
        assert plane_issues({**board, "zones": altered}, planes, ("+5V",))
    with pytest.raises(ValueError, match="不同的网络"):
        Mechanical(width_mm=55, height_mm=55, inner_planes=planes, power_partitions=["GND"])


def test_inner_layer_loss(tmp_path: Path) -> None:
    """确认按保存后的铜层枚举制造层，删去电源层必须报错。

    Args:
        tmp_path: 隔离故障压缩包的目录。
    """
    board = tmp_path / "test.kicad_pcb"
    board.write_text(
        '(kicad_pcb (layers (0 "F.Cu" signal) (1 "In1.Cu" power) (2 "In2.Cu" power) (31 "B.Cu" signal)))',
        encoding="utf8",
    )
    layers = fabrication_layers(board)
    assert layers[:4] == ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")
    archive = tmp_path / "layers.zip"
    with ZipFile(archive, "w") as target:
        for layer in layers:
            if layer != "In2.Cu":
                target.writestr("test-" + layer.replace(".", "_") + ".gbr", "%FSLAX46Y46*%\nM02*")
        target.writestr("test.drl", "M48\nM30")
    assert "In2_Cu" in check_layers(archive, "test", layers)[0]


def test_native_vias() -> None:
    """校验同位置重复过孔、孔径及网络变化。"""
    via = {"net": "GND", "x": 1, "y": 2, "hole_diameter": 12, "diameter": 24}
    plan = {"project": "test", "vias": [via]}
    Revision.model_validate(plan)
    with pytest.raises(ValueError, match="外径"):
        Revision.model_validate(dict(plan, vias=[dict(via, diameter=12)]))
    with pytest.raises(ValueError, match="重复"):
        Revision.model_validate(dict(plan, vias=[via, via]))
    receipt = {"net": "GND", "x": 1, "y": 2, "holeDiameter": 12, "diameter": 24}
    verify_via(receipt, receipt)
    for changed in (dict(receipt, net="VCC"), dict(receipt, holeDiameter=12.01)):
        with pytest.raises(ValueError, match="过孔"):
            verify_via(changed, receipt)


@KICAD
def test_supplier_charges(product: Path, options: dict) -> None:
    """验证跨供应商整单费用、合单节省及同料互斥。

    Args:
        product: 临时产品工程。
        options: 两种候选报价。
    """
    for item in options["candidates"].values():
        item["offer"]["supplier"] = "Shop"
    options["supplier_fees"] = {"Shop": "6.00"}
    path = product / "offers.json"
    path.write_text(json.dumps(options), encoding="utf8")
    assert compare_parts(product, path, 100)["recommendation"] == "baseline"
    result = compare_parts(product, path, 100, combine=True)
    best = result["alternatives"][result["recommendation"]]
    assert Decimal(best["batch_saving"]) == Decimal("2.00")
    options["candidates"]["third"] = options["candidates"]["C10"]
    options["supplier_fees"].clear()
    path.write_text(json.dumps(options), encoding="utf8")
    result = compare_parts(product, path, 100, combine=True)
    assert len(result["alternatives"]) == 5 and result["ranking"] == ["baseline"]
    assert result["status"] == "missing" and result["recommendation"] is None


def test_blank_trial(tmp_path: Path, qualification: Path) -> None:
    """模板保留实测空值，防止错误签认和覆盖既有记录。

    Args:
        tmp_path: 本次验证的独立模板目录。
        qualification: 预设实测判据的工程。
    """
    target = tmp_path / "measurements"
    result = prepare_trial(qualification, target)
    trial = json.loads((target / "trial.json").read_bytes())
    checks = json.loads((target / "criteria.json").read_bytes())["checks"]
    assert result["revision"] == trial["revision"] == design_revision(qualification)
    assert trial["values"] == dict.fromkeys(checks) and len(checks) == 4
    assert not trial["approved"] and not trial["evidence"]
    with pytest.raises(ValueError):
        record_trial(qualification, target / "trial.json")
    with pytest.raises(FileExistsError):
        prepare_trial(qualification, target)
    with pytest.raises(ValueError, match="独立目录"):
        prepare_trial(qualification, qualification / "firmware/form")


@KICAD
def test_manufacturing(tmp_path: Path, product: Path) -> None:
    """核对真实制造层、钻孔、BOM、CPL 和篡改检测。

    Args:
        tmp_path: 新制造资料的暂存目录。
        product: 含机械契约的临时工程。
    """
    output = tmp_path / "production"
    result = manufacture(product, output)
    assert result["assembly_count"] == 2
    assert result["stencil"]["status"] == "manual_review"
    with ZipFile(output / "gerber.zip") as archive:
        assert archive.testzip() is None
        assert any(name.endswith(".drl") for name in archive.namelist())
    with (output / "cpl.csv").open(encoding="utf-8-sig") as stream:
        refs = {row["Designator"] for row in csv.DictReader(stream)}
    assert refs == {"P1", "P2"}
    assert verify_release(product, output)["status"] == "pass"
    cpl = output / "cpl.csv"
    cpl.write_bytes(cpl.read_bytes().replace(b"P1,", b"TP1,"))
    manifest = output / "manifest.json"
    data = json.loads(manifest.read_bytes())
    data["files"]["cpl.csv"] = digest(cpl)
    data["contracts"] = {}
    data["assembly_count"] -= 1
    manifest.write_text(json.dumps(data), encoding="utf8")
    report = verify_release(product, output)
    assert report["status"] == "fail" and len(report["issues"]) == 3
    assert any("cpl.csv" in issue for issue in report["issues"])


@pytest.mark.parametrize(
    "outline,paste", [("board-Edge_Cuts.gbr", "board-F_Paste.gbr"), ("board.gko", "board.gtp")]
)
def test_stencil(tmp_path: Path, outline: str, paste: str) -> None:
    """用最小制造图层检查板框原点、重复开窗及禁焊膏区。

    Args:
        tmp_path: 独立的机械契约和制造压缩包目录。
        outline: 对应导出格式的板框文件名。
        paste: 顶层钢网文件名。
    """
    folder = tmp_path / "contracts"
    folder.mkdir()
    window = {"dx_mm": 0, "dy_mm": 0, "width_mm": 1, "height_mm": 0.5}
    contract = {
        "width_mm": 20,
        "height_mm": 10,
        "anchors": {"P1": {"x_mm": 4, "y_mm": 5}, "P2": {"x_mm": 14, "y_mm": 5}},
        "stencil": {
            ref: {"width_mm": 3, "height_mm": 3, "openings": openings}
            for ref, openings in (("P1", [window]), ("P2", []))
        },
    }
    (folder / "mechanical.json").write_text(json.dumps(contract), encoding="utf8")
    header = "%FSLAX46Y46*%\n%MOMM*%\n"
    edges = (
        header
        + """%ADD10C,0.05*%
D10*
X10000000Y20000000D02*
X30000000Y20000000D01*
X30000000Y10000000D01*
X10000000Y10000000D01*
X10000000Y20000000D01*
M02*"""
    )
    first = "X14000000Y15000000D03*\n"
    second = "X24000000Y15000000D03*\n"
    archive = tmp_path / "production.zip"
    for flashes, expected in [(first, "pass"), (first + first + second, "fail")]:
        with ZipFile(archive, "w") as bundle:
            bundle.writestr(outline, edges)
            bundle.writestr(paste, header + "%ADD10R,1X0.5*%\nD10*\n" + flashes + "M02*")
        report = check_stencil(tmp_path, archive)
        assert report["status"] == expected, report
        assert report["counts"] == {"P1": flashes.count(first), "P2": flashes.count(second)}
    # 模拟同一包围盒内被填成矩形的异形窗，声孔一侧会因此进锡。
    window["outline_mm"] = [[-0.5, -0.25], [0.5, -0.25], [-0.5, 0.25]]
    (folder / "mechanical.json").write_text(json.dumps(contract), encoding="utf8")
    triangle = """G36*
X13500000Y15250000D02*
X14500000Y15250000D01*
X13500000Y14750000D01*
X13500000Y15250000D01*
G37*
"""
    for shape, expected in [(triangle, "pass"), (first, "fail")]:
        with ZipFile(archive, "w") as bundle:
            bundle.writestr(outline, edges)
            bundle.writestr(paste, header + "%ADD10R,1X0.5*%\nD10*\n" + shape + "M02*")
        assert check_stencil(tmp_path, archive)["status"] == expected
    archive.write_bytes(b"invalid")
    assert check_stencil(tmp_path, archive)["status"] == "fail"
