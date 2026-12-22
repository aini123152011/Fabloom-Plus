"""覆盖采购件数、计价边界和原生物料身份核对。"""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from fabloom import sourcing
from fabloom.core.storage import write_json
from fabloom.engineering.values import nominal, resistance_ohm
from fabloom.models.schematic import Drawing
from fabloom.sourcing import cost


@pytest.fixture
def quote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """创建两个位号共用一种扩展料的报价。

    Args:
        tmp_path: 隔离的产品目录。
        monkeypatch: 以可控的器件表替代原生导出。

    Returns:
        临时报价文件路径。
    """
    identity = {"mpn": "AP2112K-3.3TRG1", "manufacturer": "Diodes Incorporated"}
    components = {ref: dict(identity, lcsc="C51118") for ref in ["U1", "U2"]}
    monkeypatch.setattr(cost, "inspect_design", lambda _: {"schematic": {"components": components}})
    path = tmp_path / "sourcing.json"
    offer = dict(
        identity,
        refs=list(components),
        stock=20,
        library="extended",
        tiers={1: "0.5", 10: "0.25"},
        moq=6,
        multiple=5,
        verified=True,
        source="测试目录",
    )
    write_json(
        path,
        {
            "captured": "2026-12-14T08:00:00+08:00",
            "currency": "USD",
            "assumptions": "模拟阶梯价",
            "offers": {"C51118": offer},
        },
    )
    return path


def test_quantity_breaks(quote: Path) -> None:
    """检查包装取整后选档，按料号计费及短缺反馈。

    Args:
        quote: 模拟报价文件。
    """
    cost = sourcing.estimate_cost(quote.parent, 2, "3")
    assert cost["status"] == "pass"
    assert cost["per_board"] == "2.7500"
    assert cost["lines"][0]["buy"] == 10
    assert sourcing.estimate_cost(quote.parent, 11, "3")["lines"][0]["shortage"] == 5
    assert sourcing.estimate_cost(quote.parent, 2)["per_board"] is None
    with pytest.raises(ValueError):
        sourcing.estimate_cost(quote.parent, 5, "NaN")


def test_material_budget(quote: Path) -> None:
    """区分实装、按料备料和最小包装，单板与整批预算独立核算。

    Args:
        quote: 两个位号共用一个阶梯报价的清单。
    """
    path = quote.parent / "contracts/cost.json"
    path.parent.mkdir()
    plan = {
        "currency": "USD",
        "self_assembly": True,
        "loss_percent": "10",
        "bom_per_board": "0.50",
        "batches": {
            "2": {"limit": "5.50", "extras": {"pcb": "2", "shipping": "1"}},
            "3": {"limit": "4", "extras": {"pcb": "1", "shipping": None}},
            "4": {"limit": "2.49", "extras": {"shipping": None}},
        },
    }
    write_json(path, plan)
    result = sourcing.estimate_cost(quote.parent, 2, also=[3, 2, 4, 3])
    assert result["status"] == "fail"
    first, pending, over = result["batches"]
    assert first["status"] == "pass" and first["bom_per_board"] == "0.50"
    assert first["known_reserve"] == "0.25" and first["known_surplus"] == "1.25"
    assert first["total"] == "5.50" and first["per_board"] == "2.7500"
    assert first["budget"]["batch_total"]["remaining"] == "0.00"
    assert first["drivers"][0]["share_percent"] == "100.00"
    assert pending["total"] is None and pending["known_total"] == "3.50"
    assert pending["missing"] == ["shipping 整批费用"]
    assert pending["budget"]["batch_total"]["status"] == "missing"
    assert pending["budget"]["batch_total"]["remaining"] is None
    assert over["status"] == "fail" and over["budget"]["batch_total"]["remaining"] == "-0.01"
    assert over["total"] is None and over["budget"]["bom_per_board"]["status"] == "pass"
    single = sourcing.estimate_cost(quote.parent, 2, bom_budget="0.4999")
    line = single["lines"][0]
    assert (line["fitted"], line["reserve"], line["surplus"]) == (4, 1, 5)
    assert single["budget"]["bom_per_board"]["remaining"] == "-0.0001"
    assert single["status"] == "fail" and single["total"] == "5.50"
    assert sourcing.estimate_cost(quote.parent, 2, self_assembly=False)["missing"] == [
        "C51118 上料费"
    ]
    with pytest.raises(ValueError, match="自行装配"):
        sourcing.estimate_cost(quote.parent, 2, "3")
    assert json.loads(path.read_bytes()) == plan


def test_cost_contract_validation(quote: Path) -> None:
    """拒绝币种不匹配、非法目标和非法对比批量，缺价时保持预算待核。

    Args:
        quote: 模拟采购快照。
    """
    path = quote.parent / "contracts/cost.json"
    path.parent.mkdir()
    for invalid in (
        {"currency": "CNY"},
        {"bom_per_board": "-0.001"},
        {"batches": {"0": {"limit": "1"}}},
        {"batches": {"2": {"extras": {"shipping": "NaN"}}}},
        {"loss_percent": 101},
    ):
        path.write_text(json.dumps({"currency": "USD"} | invalid), encoding="utf8")
        with pytest.raises(ValueError):
            sourcing.estimate_cost(quote.parent, 2)
    path.unlink()
    with pytest.raises(ValueError, match="批量"):
        sourcing.estimate_cost(quote.parent, 2, also=[0])
    data = json.loads(quote.read_bytes())
    data["offers"]["C51118"]["tiers"] = {}
    quote.write_text(json.dumps(data), encoding="utf8")
    missing = sourcing.estimate_cost(quote.parent, 2, self_assembly=True, bom_budget="1")
    assert missing["status"] == "missing" and missing["bom_per_board"] is None
    assert missing["budget"]["bom_per_board"]["status"] == "missing"
    assert not missing["drivers"] and missing["total"] is None


@pytest.mark.parametrize(
    ("value", "ohms", "status"),
    [
        ("22R", 220, "fail"),
        ("22R", 22, "pass"),
        ("40k2", 40200, "pass"),
        ("R?", 22, "missing"),
        ("0R", 0, "pass"),
    ],
)
def test_resistor_identity(quote: Path, value: str, ohms: int, status: str) -> None:
    """即便原生料号和清单一致，也核对独立取得的电阻标称值。

    Args:
        quote: 临时报价文件。
        value: 原理图用量值。
        ohms: 供应商标称阻值，单位 Ω。
        status: 期望的核验结果。
    """
    catalog = sourcing.Catalog.model_validate_json(quote.read_bytes())
    offer = catalog.offers.pop("C51118")
    offer.refs = ["R3", "R4"]
    offer.library = "basic"
    offer.manufacturer = "UNI-ROYAL"
    offer.mpn = "0603WAF2200T5E"
    catalog.offers["C22962"] = offer.model_copy(update={"resistance_ohm": ohms})
    parts = {
        ref: dict(lcsc="C22962", mpn=offer.mpn, manufacturer=offer.manufacturer, value=value)
        for ref in offer.refs
    }
    result = cost.price_batch(catalog, {"components": parts}, 2, None)
    assert result["status"] == status
    assert bool(result.get("mapping_errors")) == (status != "pass")
    assert (result["per_board"] is None) == (status != "pass")


def test_passive_units() -> None:
    """采购和电气计算共用阻值，仿真拒绝零欧姆和错误量纲。"""
    for raw, ohms in [("40k2", 40200), ("0R05", 0.05), ("4.7 kΩ", 4700), ("1M", 1e6), ("1m", 1e-3)]:
        assert nominal(raw, "R") == ohms
    assert nominal("100 nF", "C") == 1e-7
    assert resistance_ohm("0R") == 0
    for raw in ("0R", "10uF", "2.3k4", "1 2", "1 0Ω"):
        with pytest.raises(ValueError):
            nominal(raw, "R")
    with pytest.raises(ValueError):
        nominal("40k2", "C")


def test_catalog_mismatch(quote: Path) -> None:
    """拒绝同名异厂、重复计费和缺价时的虚假总额。

    Args:
        quote: 模拟报价文件。
    """
    data = json.loads(quote.read_bytes())
    offer = data["offers"]["C51118"]
    offer.update(tiers={}, stock=None)
    quote.write_text(json.dumps(data), encoding="utf-8")
    cost = sourcing.estimate_cost(quote.parent, 1, "3")
    assert cost["status"] == "missing" and cost["per_board"] is None
    offer["manufacturer"] = "TECH PUBLIC"
    quote.write_text(json.dumps(data), encoding="utf-8")
    assert sourcing.estimate_cost(quote.parent)["status"] == "fail"
    offer["refs"].append("U1")
    quote.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="重复"):
        sourcing.estimate_cost(quote.parent)


def test_refresh_prices(quote: Path) -> None:
    """使用本地报价验证缺货、缺价、时效、身份、档位和独占写入。

    Args:
        quote: 带历史报价的采购清单。
    """
    original = quote.read_bytes()
    updated = json.loads(original)
    updated["captured"] = "2026-12-15T08:00:00+08:00"
    record = updated["offers"]["C51118"]
    record.update(stock=None, tiers={}, refs=["U8"], verified=False)
    source = quote.with_name("input.json")
    source.write_text(json.dumps(updated), encoding="utf8")
    output = quote.parent / "history" / "new.json"
    assert sourcing.refresh_prices(quote.parent, output)["status"] == "missing"
    sourcing.refresh_prices(quote.parent, output, source)
    result = sourcing.estimate_cost(quote.parent, 2, "3", output)
    assert result["missing"] == ["C51118 单价", "C51118 库存"]
    assert result["per_board"] is None
    record.update(tiers={1: "0.33", 10: "0.20"}, stock=0)
    source.write_text(json.dumps(updated), encoding="utf8")
    fresh = output.with_name("out-of-stock.json")
    sourcing.refresh_prices(quote.parent, fresh, source)
    result = sourcing.estimate_cost(quote.parent, 2, "3", fresh)
    assert result["known_materials"] == "2.00" and result["issues"] == ["C51118 短缺 10 件"]
    assert json.loads(fresh.read_bytes())["offers"]["C51118"]["verified"]
    with pytest.raises(FileExistsError):
        sourcing.refresh_prices(quote.parent, quote, source)
    invalid = output.with_name("invalid.json")
    for change in (
        {"currency": "CNY"},
        {"captured": "2020-01-01T00:00:00Z"},
        {"offers": {}},
        *(
            {"offers": {"C51118": record | diff}}
            for diff in ({"stock": True}, {"mpn": "other"}, {"tiers": {1: -1}})
        ),
    ):
        source.write_text(json.dumps(updated | change), encoding="utf8")
        with pytest.raises(ValueError):
            sourcing.refresh_prices(quote.parent, invalid, source)
        assert not invalid.exists()
    assert quote.read_bytes() == original


def test_stacked_pins(drawing: dict) -> None:
    """验证重叠引脚必须同网且已接线的引脚不能标记悬空。

    Args:
        drawing: 临时的接线计划。
    """
    drawing["wires"].append(["P1.2", "P2.2"])
    drawing["nets"]["GND"] = ["P1.2", "P1.3", "P2.2"]
    drawing["stacked"] = {"P1.3": "P1.2"}
    Drawing.model_validate(drawing)
    with pytest.raises(ValidationError, match="重叠引脚"):
        Drawing.model_validate(dict(drawing, stacked={"P1.3": "P1.1"}))
    with pytest.raises(ValidationError, match="悬空引脚"):
        Drawing.model_validate(dict(drawing, no_connect=["P2.1"]))
