"""覆盖采购件数、计价边界和原生物料身份核对。"""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from fabloom import sourcing
from fabloom.adapters.kicad.author import Drawing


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
    monkeypatch.setattr(
        sourcing, "inspect_design", lambda _: {"schematic": {"components": components}}
    )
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
    sourcing.write_json(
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
