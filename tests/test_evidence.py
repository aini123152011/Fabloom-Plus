"""使用原始手册、网表及替代报价验证工程证据的作用范围。"""

import json
import os
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from fabloom import checks, sourcing
from fabloom.acceptance import assess_product
from fabloom.cli import app
from fabloom.datasheets import Citation, parameter_row, verify_document
from fabloom.electrical import Report, assignment_issues
from fabloom.extraction import extract_datasheet

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
KICAD = pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad"
)


@pytest.fixture
def climate(tmp_path: Path) -> Path:
    """创建独立的手册约束工程。

    Args:
        tmp_path: 本次测试的临时目录。

    Returns:
        已合入增量契约的工程副本。
    """
    shutil.copytree(EXAMPLES / "climate", tmp_path, dirs_exist_ok=True)
    shutil.copytree(EXAMPLES / "constraints", tmp_path, dirs_exist_ok=True)
    return tmp_path


def test_column_binding() -> None:
    """防止型号中的数字、错误单位、公式及典型值通过最大值核对。"""
    item = Citation(
        ref="U1",
        page=1,
        section="供电",
        parameter="推荐电压",
        quote="PIN5 GPIO6.5 9 mA",
        reviewed=True,
    )
    report = Report(citations={"vin": item})
    report.require_source("U1", "vin", 5, 6.5, 9, units=("V", "V", "V"))
    assert len(report.issues) == 3
    item.header = "Symbol Parameter Min Typ Max Unit"
    item.quote = "VDD Supply voltage 1.08 3.3 3.6 V"
    report = Report(citations={"vin": item})
    report.require_source("U1", "vin", 3.3, units=("V",), columns=("max",))
    assert len(report.issues) == 1
    assert parameter_row(item.header, "VIH 0.7 × VDD - - V") is None
    assert parameter_row(item.header, "VDD 1.2 3.3 V") is None
    for symbol, expected in [("PB0", []), ("PA0", ["U1 重复使用 GPIO0"])]:
        pins = [{"pin": f"U1.{i}", "net": "X", "gpio": 0, "voltage_v": 3.3} for i in (1, 2)]
        sheet = {"nets": {"X": ["U1.1", "U1.2"]}, "functions": {"U1.1": "PA0", "U1.2": symbol}}
        assert assignment_issues(pins, sheet) == expected


@KICAD
def test_real_tables(climate: Path) -> None:
    """验证三种厂商原表、原生功能名、引文回读和表头替换。

    Args:
        climate: 原生参考工程副本。
    """
    result = CliRunner().invoke(app, ["extract-datasheet", str(climate), "U2", "11,21"])
    assert result.exit_code == 0, result.output
    module = json.loads(result.stdout)
    pins = module["draft"]["electrical"]["pinmux"]
    assert pins["U2.11"]["symbol"] == "IO20/RXD" and pins["U2.11"]["gpio"] == 20
    assert pins["U2.3"]["functions"] == {"gpio": "io"}
    chip = checks.Constraints.model_validate(module["draft"])
    stress = chip.citations["U2_p21_row1"]
    assert "Absolute Maximum" in stress.section
    stress.section = chip.citations["U2_p21_row2"].section
    assert verify_document(climate, chip.documents["U2"], {"vdd": stress})["issues"]
    assert any(
        r["values"] == {"min": 3, "typ": 3.3, "max": 3.6} for r in module["parameters"].values()
    )
    regulator = extract_datasheet(climate, "U1", "5")
    assert any(r["values"] == {"min": 2.5, "max": 6.0} for r in regulator["parameters"].values())
    sensor = extract_datasheet(climate, "U3", "9,17")
    draft = checks.Constraints.model_validate(sensor["draft"])
    assert draft.electrical and draft.electrical.pinmux["U3.2"].functions == {"scl": "in"}
    assert not verify_document(climate, draft.documents["U3"], draft.citations)["issues"]
    assert not any(c.reviewed for c in draft.citations.values())
    draft.citations["U3_p9_row1"].header = "Parameter Min Max Unit"
    assert verify_document(climate, draft.documents["U3"], draft.citations)["issues"]


@KICAD
def test_shared_review(climate: Path) -> None:
    """检验单轮读取次数、旧制造包失效和下一轮重新核验。

    Args:
        climate: 已更新契约但保留原制造包的副本。
    """
    with (
        patch.object(checks, "inspect_design", wraps=checks.inspect_design) as reads,
        patch.object(checks, "verify_document", wraps=checks.verify_document) as verified,
        patch.object(sourcing, "inspect_design", wraps=sourcing.inspect_design) as cost_reads,
    ):
        result = assess_product(climate)
        assert result["checks"]["production"]["status"] == "fail"
        assert reads.call_count == 1 and cost_reads.call_count == 0 and verified.call_count == 4
        (climate / "datasheets/C82044.pdf").unlink()
        assert checks.check_constraints(climate)["status"] == "missing"


@KICAD
def test_candidate_limits(climate: Path) -> None:
    """同一报价切换保证范围，核对技术淘汰、缺证和整批评分。

    Args:
        climate: 含真实供应商快照、原生网表和 PDF 的副本。
    """
    sensor = extract_datasheet(climate, "U3", "9,17")["draft"]
    supply = sensor["citations"]["U3_p9_row1"]
    supply["reviewed"] = True
    pin = sensor["citations"]["U3_p17_pin1"]
    pin["reviewed"] = True
    contract = {
        "documents": sensor["documents"],
        "citations": {"vdd": supply},
        "electrical": {
            "supplies": [
                {"pin": "U3.3", "actual_v": [3.2, 3.4], "allowed_v": [1.08, 3.6], "evidence": "vdd"}
            ]
        },
    }
    # 附加一条未用于计算的已签认引文，验证替代方案只要求当前工况涉及的参数。
    contract["citations"]["unrelated"] = pin
    (climate / "contracts/constraints.json").write_text(json.dumps(contract), encoding="utf8")
    path = climate / "alternatives.json"
    options = json.loads(path.read_bytes())
    candidate = options["candidates"]["C2848306"]
    candidate.update(
        document=dict(sensor["documents"]["U3"], mpn=candidate["offer"]["mpn"]),
        citations={"pinout": pin, "electrical": supply},
        parameters={"vdd": supply},
    )
    candidate["offer"]["tiers"] = {"1": "0.01"}
    path.write_text(json.dumps(options), encoding="utf8")
    result = sourcing.compare_parts(climate, path, 100, "3")
    assert result["recommendation"] == "C2848306" and result["scores"]["C2848306"] == "100.00"
    assert result["alternatives"]["C2848306"]["technical"]["results"][0][
        "margin_v"
    ] == pytest.approx(0.2)
    candidate["parameters"] = {}
    path.write_text(json.dumps(options), encoding="utf8")
    result = sourcing.compare_parts(climate, path, 100, "3")
    assert result["ranking"] == ["baseline"]
    candidate["parameters"]["vdd"] = dict(supply, quote="Supply voltage VDD 1.08 3.3 3.3 V -")
    path.write_text(json.dumps(options), encoding="utf8")
    assert sourcing.compare_parts(climate, path, 100, "3")["ranking"] == ["baseline"]
    # 模拟已通过文档核验的低上限候选，单独验证求解器能够淘汰技术越界的低价方案。
    with patch.object(sourcing, "verify_document", return_value={}):
        result = sourcing.compare_parts(climate, path, 100, "3")
        assert result["ranking"] == ["baseline"]
        assert "供电范围越界" in str(result["alternatives"]["C2848306"]["technical"]["issues"])
