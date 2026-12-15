"""覆盖采购件数、计价边界和原生物料身份核对。"""

import json
from pathlib import Path
from unittest.mock import AsyncMock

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


def test_refresh_prices(quote: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """核对缺价、缺货和无效报价，并确认更新只发布到新路径。

    Args:
        quote: 带有效历史报价的采购快照。
        monkeypatch: 用可控的目录记录模拟 MCP 返回数据。
    """
    previous = quote.read_bytes()
    record = {
        "id": "C51118",
        "name": "AP2112K-3.3TRG1",
        "manufacturer": "Diodes Incorporated",
        "library_type": "extended",
    }
    monkeypatch.setenv("JLCPCB_MCP_URL", "https://example.invalid/mcp")
    monkeypatch.setattr(sourcing, "query_parts", AsyncMock(return_value={"C51118": [record]}))
    output = quote.parent / "history" / "new.json"
    sourcing.refresh_prices(quote.parent, output)
    result = sourcing.estimate_cost(quote.parent, 2, "3", output)
    assert result["missing"] == ["C51118 单价", "C51118 库存"]
    assert result["per_board"] is None

    record.update(price="0.20", stock=0)
    fresh = output.with_name("out-of-stock.json")
    sourcing.refresh_prices(quote.parent, fresh)
    result = sourcing.estimate_cost(quote.parent, 2, "3", fresh)
    assert result["known_materials"] == "2.00"
    assert result["issues"] == ["C51118 短缺 10 件"]
    with pytest.raises(FileExistsError):
        sourcing.refresh_prices(quote.parent, quote)

    invalid = output.with_name("invalid.json")
    for price, stock in [("待询", 10), ("NaN", 10), (0.2, -1), (0.2, True)]:
        record.update(price=price, stock=stock)
        with pytest.raises(ValueError, match="C51118"):
            sourcing.refresh_prices(quote.parent, invalid)
        assert not invalid.exists()
    assert quote.read_bytes() == previous


def test_stacked_pins() -> None:
    """验证共享坐标必须同网，悬空标记不得覆盖已接线的引脚。"""
    data = json.loads((Path(__file__).parents[1] / "examples/climate.json").read_bytes())
    Drawing.model_validate(data)
    data["stacked"]["J1.B9"] = "J1.A12"
    with pytest.raises(ValidationError, match="重叠引脚"):
        Drawing.model_validate(data)
    data["no_connect"].append("U2.1")
    with pytest.raises(ValidationError, match="悬空引脚"):
        Drawing.model_validate(data)
