"""用四层采样板和专业版副本复核制造、仿真、采购与实测输入。"""

import json
import os
import shutil
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest

from fabloom.acceptance import design_revision, prepare_trial, record_trial
from fabloom.adapters.kicad.read import board_data, schematic_data
from fabloom.easyeda_revision import Revision, verify_via
from fabloom.production import check_layers, fabrication_layers
from fabloom.simulation import Limits, lowpass_deck, simulate
from fabloom.sourcing import compare_parts

EXAMPLES = Path(__file__).parents[1] / "examples"
SAMPLER = EXAMPLES / "sampler"
KICAD = pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad 原生网表导出"
)


def test_inner_layer_loss(tmp_path: Path) -> None:
    """确认按保存后的铜层枚举制造层，删去电源层必须报错。

    Args:
        tmp_path: 隔离故障压缩包的目录。
    """
    board = SAMPLER / "hardware/sampler.kicad_pcb"
    layers = fabrication_layers(board)
    assert layers[:4] == ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")
    assert len(board_data(board)["vias"]) == 17
    archive = SAMPLER / "production/gerber.zip"
    assert not check_layers(archive, "sampler", layers)
    partial = tmp_path / "missing.zip"
    with ZipFile(archive) as source, ZipFile(partial, "w") as target:
        for item in source.namelist():
            if item != "sampler-In2_Cu.gbr":
                target.writestr(item, source.read(item))
    assert "In2_Cu" in check_layers(partial, "sampler", layers)[0]


@KICAD
@pytest.mark.skipif(not shutil.which("ngspice"), reason="需要 Ngspice")
def test_lowpass_mapping() -> None:
    """核对自动模型的真实时间常数，并注入跨通道错接和附加负载。"""
    result = simulate(SAMPLER, "inputs")
    assert result["status"] == "pass"
    assert result["measurements"]["a0_t50"] == pytest.approx(69.315e-6, rel=0.001)
    spec = Limits.model_validate_json((SAMPLER / "simulation/inputs.json").read_bytes())
    sheet = schematic_data(SAMPLER / "hardware/sampler.kicad_sch")
    bad = spec.lowpass["a0"].model_copy(update={"capacitor": "C2"})
    with pytest.raises(ValueError, match="网络连接"):
        lowpass_deck(sheet, {"a0": bad})
    sheet["nets"]["/ADC0"].append("R99.1")
    with pytest.raises(ValueError, match="额外负载"):
        lowpass_deck(sheet, spec.lowpass)


def test_native_vias() -> None:
    """用专业版回读清单检查过孔改网、尺寸变化、零铜环和重复坐标。"""
    plan = json.loads((EXAMPLES / "climate-stitch.json").read_bytes())
    Revision.model_validate(plan)
    via = plan["vias"][0]
    with pytest.raises(ValueError, match="外径"):
        Revision.model_validate(dict(plan, vias=[dict(via, diameter=12)]))
    with pytest.raises(ValueError, match="重复"):
        Revision.model_validate(dict(plan, vias=[via, via]))
    folder = EXAMPLES / "climate/audit/easyeda-stitch"
    before = json.loads((folder / "vias-before.json").read_bytes())
    after = json.loads((folder / "vias-after.json").read_bytes())
    assert after["count"] == before["count"] + 2
    assert before["precision"] == after["precision"] == "exact"
    actual = {row["primitiveId"]: row for row in after["vias"]}
    for row in before["vias"]:
        verify_via(actual[row["primitiveId"]], row)
    for index in (1, 2):
        receipt = json.loads((folder / f"via-write-{index}.json").read_bytes())
        verify_via(actual[receipt["primitiveId"]], receipt)
        for changed in (dict(receipt, net="VBUS"), dict(receipt, holeDiameter=12.01)):
            with pytest.raises(ValueError, match="过孔"):
                verify_via(changed, receipt)


@KICAD
def test_supplier_charges(tmp_path: Path) -> None:
    """检查合单后跨越费用临界点、互斥备选和待询费用。

    Args:
        tmp_path: 独立报价目录。
    """
    source = SAMPLER / "alternatives-scenario.json"
    assert compare_parts(SAMPLER, source, 1000, "3")["recommendation"] == "baseline"
    result = compare_parts(SAMPLER, source, 1000, "3", combine=True)
    best = result["alternatives"][result["recommendation"]]
    assert best["cost"]["supplier_fees"] == {"LCSC": "0", "SampleShop": "6.00"}
    assert Decimal(best["batch_saving"]) == Decimal("2.40")
    data = json.loads(source.read_bytes())
    data["candidates"]["third"] = data["candidates"]["sample-100n"]
    data["supplier_fees"].clear()
    quote = tmp_path / "quote.json"
    quote.write_text(json.dumps(data), encoding="utf8")
    result = compare_parts(SAMPLER, quote, 1000, "3", combine=True)
    assert len(result["alternatives"]) == 5
    assert result["status"] == "missing" and result["recommendation"] is None
    assert result["ranking"] == ["baseline"]


def test_blank_trial(tmp_path: Path) -> None:
    """模板保留实测空值，防止错误签认和覆盖既有记录。

    Args:
        tmp_path: 本次验证的独立模板目录。
    """
    target = tmp_path / "measurements"
    result = prepare_trial(SAMPLER, target)
    trial = json.loads((target / "trial.json").read_bytes())
    checks = json.loads((target / "criteria.json").read_bytes())["checks"]
    assert result["revision"] == trial["revision"] == design_revision(SAMPLER)
    assert trial["values"] == dict.fromkeys(checks) and len(checks) == 7
    assert not trial["approved"] and not trial["evidence"]
    with pytest.raises(ValueError):
        record_trial(SAMPLER, target / "trial.json")
    with pytest.raises(FileExistsError):
        prepare_trial(SAMPLER, target)
    with pytest.raises(ValueError, match="独立目录"):
        prepare_trial(SAMPLER, SAMPLER / "firmware/form")
