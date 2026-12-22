"""使用临时手册、网表及替代报价验证工程证据的作用范围。"""

import json
import os
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from fabloom import sourcing
from fabloom import verification as checks
from fabloom.cli import app
from fabloom.engineering.electrical import assignment_issues
from fabloom.manufacturing import release_inputs
from fabloom.models import Constraints
from fabloom.models.documents import Citation, parameter_row
from fabloom.models.evidence import Report
from fabloom.project.revision import design_revision
from fabloom.sourcing import evidence, selection
from fabloom.sourcing.datasheets import verify_document
from fabloom.sourcing.extraction import extract_datasheet
from fabloom.verification import check_constraints, inputs

KICAD = pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad"
)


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


@pytest.fixture
def documented(product: Path, manual: bytes) -> Path:
    """为第一个端点登记手册并绑定供电限制。

    Args:
        product: 含两枚端点的原生输入。
        manual: 可检索的临时 PDF。

    Returns:
        带手册和已核对参数的产品目录。
    """
    (product / "datasheets/test.pdf").write_bytes(manual)
    draft = extract_datasheet(
        product, "P1", "1", "test.pdf", "Revision 1", "https://example.org/test.pdf"
    )["draft"]
    supply = draft["citations"]["P1_p1_row1"]
    pin = draft["citations"]["P1_p1_pin1"]
    contract = {
        "documents": draft["documents"],
        "citations": {"vdd": dict(supply, reviewed=True), "unused": dict(pin, reviewed=True)},
        "electrical": {
            "supplies": [
                {"pin": "P1.1", "actual_v": [3.2, 3.4], "allowed_v": [2.5, 3.6], "evidence": "vdd"}
            ]
        },
    }
    (product / "contracts/constraints.json").write_text(json.dumps(contract), encoding="utf8")
    return product


@KICAD
def test_tables(documented: Path) -> None:
    """从已登记的手册提取引脚与表格，并拒绝替换表头和章节。

    Args:
        documented: 含单页参数表的临时工程。
    """
    result = CliRunner().invoke(app, ["extract-datasheet", str(documented), "P1", "1"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["parameters"]["P1_p1_row1"]["values"] == {"min": 2.5, "typ": 3.3, "max": 3.6}
    spec = Constraints.model_validate(data["draft"])
    assert spec.electrical.pinmux["P1.1"].functions == {"io": "io"}
    assert not any(item.reviewed for item in spec.citations.values())
    doc = spec.documents["P1"]
    assert not verify_document(documented, doc, spec.citations)["issues"]
    supply = spec.citations["P1_p1_row1"]
    for changes in ({"header": "Parameter Min Max Unit"}, {"section": "Absolute Maximum"}):
        assert verify_document(documented, doc, {"vdd": supply.model_copy(update=changes)})[
            "issues"
        ]


@KICAD
def test_shared_review(documented: Path) -> None:
    """同轮只核验一次，手册变化后检测旧验收与制造指纹失效。

    Args:
        documented: 含单页参数表的临时工程。
    """
    with (
        patch.object(inputs, "read_design", wraps=inputs.read_design) as reads,
        patch.object(evidence, "verify_document", wraps=evidence.verify_document) as verified,
    ):
        _, result = checks.review_design(documented)
        assert result["contracts"]["status"] == "pass", result
        assert reads.call_count == verified.call_count == 1
    before = design_revision(documented), release_inputs(documented)
    manual = documented / "datasheets/test.pdf"
    original_verify = evidence.verify_document

    def replace_manual(*args, **kwargs) -> dict:
        """在引文核对结束后模拟外部编辑器替换手册。

        Args:
            *args: 原始引文核验参数。
            **kwargs: 原始核验选项。

        Returns:
            变更前的核验结果。
        """
        report = original_verify(*args, **kwargs)
        manual.write_bytes(manual.read_bytes() + b"\n")
        return report

    with (
        patch.object(evidence, "verify_document", side_effect=replace_manual),
        pytest.raises(ValueError, match="复核期间"),
    ):
        check_constraints(documented)
    assert design_revision(documented) != before[0] and release_inputs(documented) != before[1]
    changed = checks.validate_contracts(documented)
    assert changed["status"] == "fail" and "摘要" in str(changed["issues"])
    manual.unlink()
    assert check_constraints(documented)["status"] == "missing"


@KICAD
def test_candidate_limits(documented: Path, options: dict) -> None:
    """验证供电越界淘汰低价候选，并检查缺证和整批评分。

    Args:
        documented: 含已签认工况的临时工程。
        options: 同一时刻的备选报价。
    """
    contract = json.loads((documented / "contracts/constraints.json").read_bytes())
    supply = contract["citations"]["vdd"]
    pin = contract["citations"]["unused"]
    path = documented / "options.json"
    del options["candidates"]["C20"]
    candidate = options["candidates"]["C10"]
    candidate.update(
        document=dict(contract["documents"]["P1"], mpn=candidate["offer"]["mpn"]),
        citations={"pinout": pin, "electrical": supply},
        parameters={"vdd": supply},
    )
    candidate["offer"]["tiers"] = {"1": "0.01"}
    path.write_text(json.dumps(options), encoding="utf8")
    result = sourcing.compare_parts(documented, path, 100, "3")
    assert result["recommendation"] == "C10" and result["scores"]["C10"] == "100.00"
    performance = sourcing.compare_parts(documented, path, 100, "3", mode=sourcing.Mode.PERFORMANCE)
    assert performance["recommendation"] == "C10"
    assert performance["metrics"]["C10"]["supply_margin_v"] == pytest.approx(0.2)
    assert result["alternatives"]["C10"]["technical"]["results"][0]["margin_v"] == pytest.approx(
        0.2
    )
    candidate["parameters"] = {}
    path.write_text(json.dumps(options), encoding="utf8")
    result = sourcing.compare_parts(documented, path, 100, "3")
    assert result["ranking"] == ["baseline"]
    candidate["parameters"]["vdd"] = dict(supply, quote="VDD Supply voltage 2.5 3.3 3.3 V")
    path.write_text(json.dumps(options), encoding="utf8")
    assert sourcing.compare_parts(documented, path, 100, "3")["ranking"] == ["baseline"]
    # 模拟已通过文档核验的低上限候选，单独验证求解器能够淘汰技术越界的低价方案。
    with patch.object(selection, "verify_document", return_value={}):
        result = sourcing.compare_parts(documented, path, 100, "3")
        assert result["ranking"] == ["baseline"]
        assert "供电范围越界" in str(result["alternatives"]["C10"]["technical"]["issues"])
