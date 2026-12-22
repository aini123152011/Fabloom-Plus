"""用独立料号和模拟的国内开放平台响应核对签名、缓存与报价快照。"""

import base64
import hmac
import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from typer.testing import CliRunner

from fabloom.cli import app
from fabloom.design.brainstorm import brainstorm
from fabloom.project import initialize, write_json
from fabloom.sourcing import Catalog, refresh_prices
from fabloom.sourcing.cache import price
from fabloom.sourcing.providers import Provider, jlc


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> tuple[dict, list]:
    """按官方请求和响应字段模拟商城、贴片库和制板计价。

    Args:
        monkeypatch: 隔离真实的账户配置和网络请求。

    Returns:
        各接口可变的响应，以及实际收到的路径和请求体。
    """
    for key, value in [
        ("APP_ID", "test-app"),
        ("ACCESS_KEY", "fake-ak"),
        ("SECRET_KEY", "test-only"),
    ]:
        monkeypatch.setenv("JLC_OPENAPI_" + key, value)
    calls: list[tuple[str, dict]] = []
    product = {"productId": 18102, "productCode": "C17414"}
    responses = {
        jlc.PRICE: [
            dict(
                product,
                priceList=[
                    {"startStep": 1, "originPrice": 0.034, "discountedPrice": 0.02},
                    {"startStep": 10, "originPrice": 0.015, "discountedPrice": None},
                ],
            )
        ],
        jlc.STOCK: [dict(product, szvalidNumber=8, jsValidNumber=4)],
        jlc.SEARCH: [
            dict(
                product, productModel="0805W8F1002T5E", brandName="UNI-ROYAL(厚声)", standard="0805"
            )
        ],
        jlc.SMT: [
            {
                "componentCode": "C17414",
                "componentModel": "0805W8F1002T5E",
                "componentBrand": "UNI-ROYAL(厚声)",
                "componentSpecification": "0805",
                "stockNum": 100000,
                "smtComponentPriceInfoVOList": [
                    {"startNumber": 1, "endNumber": 50200, "productPrice": 0.01010},
                    {"startNumber": 50200, "endNumber": -1, "productPrice": 0.00470},
                ],
            }
        ],
        jlc.PCB: {"internetPayTotalMoney": 70.00, "projectMoney": 40, "expressMoney": None},
    }

    def handle(request: httpx.Request) -> httpx.Response:
        """按实际发送的 UTF-8 字节校验 JOP 认证头。

        Args:
            request: 客户端交给 HTTP 传输层的真实请求。

        Returns:
            带追踪编号的模拟响应。
        """
        path = request.url.path
        assert request.method == "POST" and str(request.url) == "https://open-api.jlc.com" + path
        assert request.headers["Content-Type"] == "application/json"
        auth = request.headers["Authorization"]
        assert auth.startswith('JOP appid="test-app",accesskey="fake-ak",')
        fields = dict(re.findall(r'(\w+)="([^"]+)"', auth))
        assert re.fullmatch(r"[a-zA-Z0-9]{32}", fields["nonce"])
        prefix = f"POST\n{path}\n{fields['timestamp']}\n{fields['nonce']}\n".encode()
        digest = hmac.digest(b"test-only", prefix + request.content + b"\n", "sha256")
        assert base64.b64decode(fields["signature"]) == digest
        calls.append((path, json.loads(request.content)))
        data = responses[path]
        if isinstance(data, httpx.Response):
            return data
        return httpx.Response(
            200,
            headers={"J-Trace-ID": "trace-123"},
            json={
                "code": 0 if path == jlc.STOCK else 200,
                "successful": True,
                "data": data,
            },
        )

    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handle), **kw)
    )
    return responses, calls


@pytest.fixture
def board(tmp_path: Path) -> Path:
    """创建两个位号共用同种电阻的测试清单。

    Args:
        tmp_path: 独立测试目录。

    Returns:
        临时清单所在目录。
    """
    offer = dict(
        mpn="0805W8F1002T5E",
        manufacturer="UNI-ROYAL",
        refs=["R1", "R2"],
        moq=5,
        multiple=5,
        library="extended",
        verified=True,
        source="fixture",
    )
    data = dict(
        captured="2025-01-01T00:00:00Z",
        currency="CNY",
        assumptions="fixture",
        offers={"C17414": offer},
    )
    (tmp_path / "sourcing.json").write_text(json.dumps(data), encoding="utf8")
    return tmp_path


def test_route_prices(api: tuple, board: Path) -> None:
    """合并候选路线的在线询价，按各自位号和包装核对采购缺口。

    Args:
        api: 嘉立创国内接口模拟响应。
        board: 独立报价清单目录。
    """
    _, calls = api
    root = board / "sensor"
    initialize(root)
    write_json(
        root / "contracts/cost.json",
        {"currency": "CNY", "bom_per_board": "1", "self_assembly": True},
    )
    brainstorm(root, "idea", "对比两种采样方式")
    catalog = json.loads((board / "sourcing.json").read_bytes())
    write_json(root / "a.json", catalog)
    catalog["offers"]["C17414"]["refs"].append("R3")
    write_json(root / "b.json", catalog)
    common = dict(
        features=["采样"], demand=dict(input_v=[3, 4], peak_ma=10, width_mm=20, height_mm=10)
    )
    draft = dict(
        must_have=["采样"],
        acceptance=["每秒 1 次"],
        limits=dict(supply_v=3.3, peak_ma=20, width_mm=20, height_mm=10),
        routes={key: dict(common, solution=key, catalog=f"{key}.json") for key in ("a", "b")},
    )
    (root / "tasks/idea/proposal.json").write_text(json.dumps(draft), encoding="utf-8")
    reply = CliRunner().invoke(app, ["feasibility", str(root), "idea", "--online"])
    assert reply.exit_code == 0, reply.output
    result = json.loads(reply.stdout)
    assert result["recommended"] == "a" and len(calls) == 3
    cost = result["routes"]["a"]["cost"]
    assert cost["known_total"] == "0.150" and not cost["native_verified"]
    assert result["routes"]["b"]["cost"]["lines"][0]["shortage"] == 3
    assert result["routes"]["b"]["status"] == "fail"
    assert json.loads((root / "b.json").read_bytes()) == catalog


def test_mall_command_and_cache(api: tuple, tmp_path: Path) -> None:
    """核对实际请求、原价、分仓、缓存隔离、损坏恢复和强制刷新。

    Args:
        api: 模拟的开放平台。
        tmp_path: 测试缓存目录。
    """
    responses, calls = api
    result = CliRunner().invoke(
        app, ["price", "c17414", "--region", "cn", "--cache", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["tiers"] == {"1": "0.02", "10": "0.015"}
    assert data["original_tiers"]["1"] == "0.034" and data["stock"] == 12
    assert data["traces"][0]["trace_id"] == "trace-123" and not data["cached"]
    assert calls == [
        ("/lcsc/openapi/product/get/price/by/code", {"productCodeList": ["C17414"]}),
        ("/lcsc/openapi/stock/select/all/stock/by/id", {"productCodeList": ["C17414"]}),
        ("/lcsc/openapi/product/search/global", {"keyword": "C17414"}),
    ]
    cache = next(tmp_path.glob("*.json"))
    assert "test-only" not in cache.read_text(encoding="utf8") and "fake-ak" not in result.stdout
    assert price("C17414", cache=tmp_path)["cached"] and len(calls) == 3
    cached = json.loads(cache.read_bytes())
    cached["captured"] = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    cache.write_text(json.dumps(cached))
    assert not price("C17414", cache=tmp_path)["cached"]
    cache.write_text("{")
    assert not price("C17414", cache=tmp_path)["cached"]
    responses[jlc.STOCK][0]["jsValidNumber"] = None
    missing = price("C17414", cache=tmp_path, max_age_minutes=0)
    assert missing["stock"] is None and missing["status"] == "missing"
    assert missing["warehouses"] == {"gd": 8, "js": None}
    smt = price("C17414", provider=Provider.SMT, cache=tmp_path)
    assert not smt["cached"] and smt["warehouses"] == {"smt": 100000}
    assert calls[-1] == (
        "/smtOpenApi/smtComponent/selectComponentInfoByCodes",
        {"componentCodeList": ["C17414"]},
    )
    assert len(list(tmp_path.glob("*.json"))) == 2


def test_refresh_and_smt_breaks(api: tuple, board: Path) -> None:
    """按编号保留工程条件，检验共享边界、有限末档和空价格。

    Args:
        api: 可修改的模拟响应。
        board: 只有一种料的独立工程。
    """
    responses, _ = api
    old = (board / "sourcing.json").read_bytes()
    result = CliRunner().invoke(app, ["refresh-prices", str(board), "--online"])
    assert result.exit_code == 0, result.output
    output = Path(json.loads(result.stdout)["path"])
    assert output.parent == board / "quotes"
    catalog = Catalog.model_validate_json(output.read_bytes())
    item = catalog.offers["C17414"]
    assert item.verified and item.refs == ["R1", "R2"] and item.stock == 12
    assert item.library == "extended" and item.setup is None and item.purchase_quantity(6) == 10
    assert catalog.provider == Provider.LCSC and len(catalog.traces) == 3
    tiers = responses[jlc.SMT][0]["smtComponentPriceInfoVOList"]
    tiers[1]["endNumber"] = 60000
    smt = board / "smt.json"
    refresh_prices(board, smt, online=True, provider=Provider.SMT)
    item = Catalog.model_validate_json(smt.read_bytes()).offers["C17414"]
    assert item.price_at(50199) == (1, Decimal("0.01010"))
    assert item.price_at(50200) == (50200, Decimal("0.00470"))
    assert item.price_at(60001) == (None, None)
    tiers[1]["productPrice"] = None
    assert refresh_prices(board, online=True, provider=Provider.SMT)["missing"] == ["C17414 单价"]
    assert (board / "sourcing.json").read_bytes() == old


def test_bad_response_is_not_published(api: tuple, board: Path) -> None:
    """拒绝漏料、错误身份、请求失败和价格区间缺口。

    Args:
        api: 可控的接口结果。
        board: 临时工程。
    """
    responses, _ = api
    output = board / "invalid.json"
    old = (board / "sourcing.json").read_bytes()
    for path, data in [
        (jlc.STOCK, []),
        (jlc.PRICE, responses[jlc.PRICE] * 2),
        (jlc.SEARCH, [dict(responses[jlc.SEARCH][0], productId=22)]),
        (jlc.SEARCH, [dict(responses[jlc.SEARCH][0], productModel="other")]),
        (jlc.SEARCH, [dict(responses[jlc.SEARCH][0], brandName="other")]),
        (jlc.PRICE, httpx.Response(200, json={"code": 200, "successful": False, "data": []})),
        (jlc.PRICE, httpx.Response(302, headers={"location": "https://invalid.example"})),
        (jlc.PRICE, httpx.Response(403, text="test-only")),
    ]:
        original = responses[path]
        responses[path] = data
        with pytest.raises(ValueError) as error:
            refresh_prices(board, output, online=True)
        assert "test-only" not in str(error.value) and not output.exists()
        responses[path] = original
    responses[jlc.SMT][0]["smtComponentPriceInfoVOList"][0]["endNumber"] = 2
    with pytest.raises(ValueError, match="区间"):
        refresh_prices(board, output, online=True, provider=Provider.SMT)
    assert not output.exists() and (board / "sourcing.json").read_bytes() == old


def test_configuration_and_explicit_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """缺少凭据时给出可操作诊断，并限制国内接口的适用地区。

    Args:
        tmp_path: 隔离真实用户配置的目录。
        monkeypatch: 暂时移除进程配置。
    """
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for suffix in ("APP_ID", "ACCESS_KEY", "SECRET_KEY"):
        monkeypatch.delenv("JLC_OPENAPI_" + suffix, raising=False)
    with pytest.raises(ValueError, match="JLC_OPENAPI_APP_ID"):
        price("C17414")
    with pytest.raises(ValueError, match="国内"):
        price("C17414", region="us")
    config = tmp_path / ".jlc-openapi-config.json"
    config.write_text(json.dumps({"endpoint": "https://invalid.example", "sk": "test-only"}))
    with pytest.raises(ValueError, match="国内"):
        price("C17414")


def test_discovery_and_batches(api: tuple) -> None:
    """核对候选来源以及超过单批上限时的分批、乱序匹配。

    Args:
        api: 模拟的国内开放平台。
    """
    from fabloom.sourcing.optimization import _discover

    responses, calls = api
    results = _discover([{"code": "C1", "mpn": "0805W8F1002T5E"}])
    assert results["status"] == "manual_review" and results["matches"]["C1"][0]["code"] == "C17414"
    assert calls[-1][1] == {"keyword": "0805W8F1002T5E"}
    codes = [f"C{i}" for i in range(1, 52)]
    with httpx.Client() as http:
        client = jlc.JlcClient(http)
        parts = [dict(responses[jlc.SMT][0], componentCode=code) for code in codes]
        with patch.object(client, "_post", side_effect=[parts[:50][::-1], parts[50:]]) as post:
            batch = client.components(codes, Provider.SMT)
        assert post.call_count == 2 and set(batch.parts) == set(codes)
        assert post.call_args.args[1] == {"componentCodeList": ["C51"]}


def test_pcb_command(api: tuple, tmp_path: Path) -> None:
    """核对中文工艺签名和整批支付总额，拒绝无效板数。

    Args:
        api: 模拟的开放平台。
        tmp_path: 工艺文件目录。
    """
    responses, calls = api
    spec = tmp_path / "pcb.json"
    tech = dict(
        plateType=1,
        stencilLayer="2",
        stencilLength=6.34,
        stencilWidth=5.23,
        stencilCounts=5,
        stencilPly=1.6,
        cuprumThickness=1,
        testProduct="全部测试",
    )
    spec.write_text(json.dumps({"orderTechnical": tech}), encoding="utf8")
    result = CliRunner().invoke(app, ["pcb-price", str(spec)])
    quote = json.loads(result.stdout)
    assert quote["status"] == "pass" and Decimal(quote["total"]) == 70
    assert calls == [("/pcb/onlinePrice/get", {"orderTechnical": tech})]
    responses[jlc.PCB]["internetPayTotalMoney"] = None
    assert jlc.pcb_price(spec)["status"] == "missing"
    tech["stencilCounts"] = True
    spec.write_text(json.dumps({"orderTechnical": tech}))
    with pytest.raises(ValueError, match="板数"):
        jlc.pcb_price(spec)
    assert len(calls) == 2


def test_module_route_prices(api: tuple, board: Path) -> None:
    """用嘉立创模拟响应补齐模块缺价，跨路线仅查询一次，保留原快照。

    Args:
        api: 模拟商城、贴片及库存接口。
        board: 缺价的独立测试清单。
    """
    root = board / "load"
    initialize(root)
    write_json(root / "sourcing.json", json.loads((board / "sourcing.json").read_bytes()))
    parts = [
        dict(
            reference=ref,
            symbol="Device:R",
            value="10k",
            at=[x, 50],
            properties={"LCSC": "C17414", "Manufacturer": "UNI-ROYAL", "MPN": "0805W8F1002T5E"},
        )
        for ref, x in [("R1", 30), ("R2", 60)]
    ]
    write_json(
        root / "drawing.json",
        dict(parts=parts, wires=[["R1.1", "R2.1"]], nets={"VIN": ["R1.1", "R2.1"]}),
    )
    spec = dict(
        key="input@1.0.0",
        title="负载",
        drawing="drawing.json",
        width_mm=10,
        height_mm=5,
        ports={"VIN": dict(kind="power", direction="in", voltage_v=[3, 4], peak_ma=10)},
        layout=["测试"],
    )
    write_json(root / "spec.json", spec)
    runner = CliRunner()
    publication = runner.invoke(
        app,
        [
            "module",
            "publish",
            str(root),
            str(root / "spec.json"),
            "--workspace",
            str(board),
            "--reference",
        ],
    )
    assert publication.exit_code == 0, publication.stdout
    record = Path(json.loads(publication.stdout)["path"])
    before = record.read_bytes()
    target = board / "system"
    initialize(target)
    brainstorm(target, "idea", "比较用量")
    write_json(
        target / "contracts/cost.json", dict(currency="CNY", bom_per_board=1, self_assembly=True)
    )
    plan = dict(
        modules={"input": spec["key"]},
        instances=[dict(block="input", refs={"R1": "R1", "R2": "R2"}, nets={"VIN": "VIN"})],
        external=["VIN"],
    )
    write_json(target / "plan.json", plan)
    proposal = dict(
        must_have=["采样"],
        acceptance=["每秒采样"],
        limits=dict(supply_v=3.3, peak_ma=100, width_mm=15, height_mm=8),
        routes={
            key: dict(solution=key, features=["采样"], assembly="plan.json") for key in ("a", "b")
        },
    )
    (target / "tasks/idea/proposal.json").write_text(json.dumps(proposal))
    args = ["feasibility", str(target), "idea"]
    local = runner.invoke(app, args)
    assert (
        local.exit_code == 2
        and json.loads(local.stdout)["routes"]["a"]["cost"]["bom_per_board"] is None
    )
    online = runner.invoke(app, [*args, "--online"])
    assert online.exit_code == 0, online.stdout
    result = json.loads(online.stdout)
    assert len(api[1]) == 3 and result["routes"]["b"]["cost"]["total"] == "0.150"
    bundle = target / "priced"
    response = runner.invoke(
        app,
        [
            "compose",
            str(target / "plan.json"),
            "--project",
            str(target),
            "--online",
            "--output",
            str(bundle),
        ],
    )
    assert response.exit_code == 0, response.stdout
    catalog = Catalog.model_validate_json((bundle / "sourcing.json").read_bytes())
    assert catalog.provider == Provider.LCSC and catalog.offers["C17414"].stock == 12
    assert json.loads((bundle / "cost.json").read_bytes())["total"] == "0.150"
    assert record.read_bytes() == before
