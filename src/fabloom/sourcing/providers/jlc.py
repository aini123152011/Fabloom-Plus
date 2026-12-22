"""使用国内嘉立创开放平台 JOP 签名查询元器件和制板价格。"""

import base64
import hmac
import json
import os
import re
import secrets
import time
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

import httpx

from .base import PartQuote, Provider, QuoteBatch

HOST = "https://open-api.jlc.com"
PRICE = "/lcsc/openapi/product/get/price/by/code"
STOCK = "/lcsc/openapi/stock/select/all/stock/by/id"
SEARCH = "/lcsc/openapi/product/search/global"
SMT = "/smtOpenApi/smtComponent/selectComponentInfoByCodes"
PCB = "/pcb/onlinePrice/get"


def _credentials() -> tuple[str, str, str]:
    """读取国内开放平台 CLI 环境变量和用户级配置。

    Returns:
        应用编号、访问编号和签名密钥，环境变量优先。

    Raises:
        ValueError: 配置缺失、站点不符或字段格式错误。
    """
    path = Path.home() / ".jlc-openapi-config.json"
    fields = {"APP_ID": "appId", "ACCESS_KEY": "ak", "SECRET_KEY": "sk"}
    config: dict[str, str] = {}
    if path.is_file() and not all(os.getenv("JLC_OPENAPI_" + key) for key in fields):
        try:
            config = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            raise ValueError("无法读取嘉立创开放平台用户配置。") from None
        if not isinstance(config, dict) or config.get("endpoint", HOST) not in (HOST, HOST + "/"):
            raise ValueError("请使用嘉立创国内开放平台的用户配置。")
    app, access, secret = [
        os.getenv("JLC_OPENAPI_" + key) or config.get(name, "") for key, name in fields.items()
    ]
    if not all(isinstance(value, str) and value.strip() for value in (app, access, secret)):
        raise ValueError(
            "请配置嘉立创国内开放平台 JLC_OPENAPI_APP_ID、JLC_OPENAPI_ACCESS_KEY 和 JLC_OPENAPI_SECRET_KEY。详见 https://open.jlc.com/develop-guide?doc=config"
        )
    if not all(re.fullmatch(r"[a-zA-Z0-9_-]+", value) for value in (app, access)):
        raise ValueError("嘉立创应用编号或访问编号格式无效。")
    return app, access, secret


def _index(rows: Any, key: str, codes: list[str]) -> dict[str, dict]:
    """按编号匹配批量响应。

    Args:
        rows: 接口返回的记录数组。
        key: 料号字段名。
        codes: 本批请求的立创编号。

    Returns:
        与请求一一对应的记录。

    Raises:
        ValueError: 响应结构异常、重复、遗漏或错料。
    """
    if not isinstance(rows, list):
        raise ValueError("嘉立创未返回物料列表。")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get(key), str):
            raise ValueError("嘉立创物料记录缺少编号。")
        code = row[key].upper()
        if code in result or code not in codes:
            raise ValueError("嘉立创返回了重复或未请求的物料。")
        result[code] = row
    if missing := set(codes) - result.keys():
        raise ValueError(f"嘉立创未返回料号 {sorted(missing)}。")
    return result


def _tiers(row: dict, code: str, smt: bool) -> dict:
    """解析折扣阶梯和贴片价格覆盖范围。

    Args:
        row: 供应商的商品记录。
        code: 需核对的订货编号。
        smt: 是否使用贴片厂阶梯格式。

    Returns:
        实际价格档、商城原价档和最高可计价件数。

    Raises:
        ValueError: 档位冲突、数量不合法或区间不连续。
    """
    rows = row.get("smtComponentPriceInfoVOList" if smt else "priceList")
    if rows is None:
        return {"tiers": {}}
    if not isinstance(rows, list):
        raise ValueError(f"{code} 阶梯价格式无效。")
    prices, originals, ends = {}, {}, {}
    for item in rows:
        if (
            not isinstance(item, dict)
            or item.get("componentCode", code) != code
            or item.get("componentId", row.get("componentId")) != row.get("componentId")
        ):
            raise ValueError(f"{code} 的价格记录与物料不符。")
        start = item.get("startNumber" if smt else "startStep")
        if type(start) is not int or start < 1 or start in prices:
            raise ValueError(f"{code} 的阶梯起点无效或重复。")
        if smt:
            end = item.get("endNumber")
            if type(end) is not int or end != -1 and end < start:
                raise ValueError(f"{code} 的贴片价格区间无效。")
            ends[start] = end
            prices[start] = item.get("productPrice")
        else:
            if item.get("originPrice") is not None:
                originals[start] = item["originPrice"]
            price = item.get("discountedPrice")
            prices[start] = price if price is not None else originals.get(start)
    steps = sorted(ends)
    for start, following in zip(steps, steps[1:], strict=False):
        if ends[start] not in (following, following - 1):
            raise ValueError(f"{code} 的贴片价格区间存在缺口或重叠。")
    last = ends[steps[-1]] if steps else -1
    # 不完整的阶梯不能沿用上一档单价，否则会误报可采购的整批金额。
    if any(price is None for price in prices.values()):
        prices = {}
    return {
        "tiers": prices,
        "original_tiers": originals,
        "max_priced_quantity": None if last == -1 else last,
    }


class JlcClient:
    """国内开放平台的报价客户端，复用同一轮的连接和应用配置。

    Attributes:
        traces: 各次请求对应的接口和追踪编号。
    """

    def __init__(self, client: httpx.Client):
        """绑定本轮网络连接和凭据。

        Args:
            client: 由调用方管理生命周期的 HTTP 客户端。
        """
        self._client = client
        self._app, self._access, self._secret = _credentials()
        self.traces: list[dict[str, str]] = []

    def cache_name(self, codes: list[str], provider: Provider) -> str:
        """为同一应用和采购条件生成独立缓存文件名。

        Args:
            codes: 已排序的立创编号列表。
            provider: 当前报价渠道。

        Returns:
            仅含摘要的文件名。
        """
        scope = json.dumps([self._app, self._access, provider, codes])
        return f"jlc-{sha256(scope.encode()).hexdigest()}.json"

    def _post(self, path: str, payload: dict) -> Any:
        """对实际发送的 UTF-8 字节签名，检查 HTTP 和业务结果。

        Args:
            path: 报价接口路径。
            payload: 查询参数。

        Returns:
            业务响应的 data 字段，价格按十进制解析。

        Raises:
            ValueError: 请求失败、未获授权或响应异常。
        """
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        stamp = int(time.time())
        nonce = secrets.token_hex(16)
        message = f"POST\n{path}\n{stamp}\n{nonce}\n{body}\n"
        signature = base64.b64encode(
            hmac.digest(self._secret.encode(), message.encode(), "sha256")
        ).decode()
        auth = (
            f'JOP appid="{self._app}",accesskey="{self._access}",nonce="{nonce}",'
            f'timestamp="{stamp}",signature="{signature}"'
        )
        try:
            response = self._client.post(
                HOST + path,
                content=body.encode(),
                follow_redirects=False,
                headers={
                    "Authorization": auth,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
        except httpx.HTTPError:
            raise ValueError(f"嘉立创 {path} 网络请求失败，请核对网络连接。") from None
        trace = response.headers.get("J-Trace-ID", "")
        self.traces.append({"path": path, "trace_id": trace})
        if response.status_code != 200:
            raise ValueError(
                f"嘉立创 {path} 返回 HTTP {response.status_code}，请核对应用权限和配置。追踪编号 {trace}"
            )
        try:
            result = response.json(parse_float=Decimal)
        except ValueError:
            raise ValueError(f"嘉立创 {path} 响应无法解析。追踪编号 {trace}") from None
        if not isinstance(result, dict):
            raise ValueError(f"嘉立创 {path} 响应格式无效。")
        code = result.get("code")
        # 库存文档示例使用 0 和 successful=true，其他接口常用 200。
        ok = code in (200, "200") or (
            path == STOCK and str(code) == "0" and result.get("successful") is True
        )
        if (
            not ok
            or result.get("successful", True) is not True
            or result.get("success", True) is not True
            or result.get("data") is None
        ):
            raise ValueError(f"嘉立创 {path} 业务查询失败。追踪编号 {trace}")
        return result["data"]

    def components(self, codes: list[str], provider: Provider) -> QuoteBatch:
        """逐批查询价格和库存，按编号核对返回顺序。

        Args:
            codes: 立创编号列表。
            provider: 商城自购或嘉立创代贴渠道。

        Returns:
            本轮报价及追踪信息。

        Raises:
            ValueError: 编号、库存、价格或商品身份异常。
        """
        if not codes or any(not re.fullmatch(r"C[0-9]+", code) for code in codes):
            raise ValueError("嘉立创需要 C 加数字的立创物料编号。")
        captured = datetime.now(UTC)
        self.traces.clear()
        quotes: dict[str, PartQuote] = {}
        for start in range(0, len(codes), 50):
            batch = codes[start : start + 50]
            if provider == Provider.LCSC:
                quotes.update(self._mall(batch))
            else:
                rows = self._post(SMT, {"componentCodeList": batch})
                for code, row in _index(rows, "componentCode", batch).items():
                    quotes[code] = PartQuote(
                        mpn=row.get("componentModel", ""),
                        manufacturer=row.get("componentBrand", ""),
                        package=row.get("componentSpecification"),
                        warehouses={"smt": row.get("stockNum")},
                        source=HOST + SMT,
                        **_tiers(row, code, True),
                    )
        return QuoteBatch(provider=provider, captured=captured, parts=quotes, traces=self.traces)

    def _mall(self, codes: list[str]) -> dict[str, PartQuote]:
        """按商城 C 编号匹配商品、折扣阶梯和两仓可用库存。

        Args:
            codes: 本批查询的立创编号。

        Returns:
            已交叉核对的商城报价。

        Raises:
            ValueError: 匹配不唯一或不同接口给出的商品 ID 不一致。
        """
        payload = {"productCodeList": codes}
        prices = _index(self._post(PRICE, payload), "productCode", codes)
        stocks = _index(self._post(STOCK, payload), "productCode", codes)
        quotes = {}
        for code in codes:
            matches = self._post(SEARCH, {"keyword": code})
            if not isinstance(matches, list):
                raise ValueError(f"{code} 商品查询结果无效。")
            hits = [
                item
                for item in matches
                if isinstance(item, dict) and str(item.get("productCode")).upper() == code
            ]
            if len(hits) != 1:
                raise ValueError(f"{code} 缺少唯一的商品匹配。")
            product, price, stock = hits[0], prices[code], stocks[code]
            if type(product.get("productId")) is not int or any(
                item.get("productId") != product.get("productId") for item in (price, stock)
            ):
                raise ValueError(f"{code} 的商品、价格和库存编号不一致。")
            gd = stock.get("szValidNumber", stock.get("szvalidNumber"))
            js = stock.get("jsValidNumber", stock.get("jsvalidNumber"))
            quotes[code] = PartQuote(
                mpn=product.get("productModel", ""),
                manufacturer=product.get("brandName", ""),
                package=product.get("standard"),
                warehouses={"gd": gd, "js": js},
                source=HOST + PRICE,
                **_tiers(price, code, False),
            )
        return quotes

    def search(self, keyword: str) -> list[dict]:
        """按型号或规格检索商城的备选线索，供查手册和确认封装。

        Args:
            keyword: 厂商型号或经过设计人员确认的搜索词。

        Returns:
            包含立创编号、型号、品牌、封装和描述的待核实商品。

        Raises:
            ValueError: 搜索响应格式无效。
        """
        rows = self._post(SEARCH, {"keyword": keyword})
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError("嘉立创商品搜索结果无效。")
        return [
            {
                "code": row["productCode"],
                "mpn": row["productModel"],
                "manufacturer": row["brandName"],
                "package": row.get("standard"),
                "description": row.get("description"),
            }
            for row in rows
            if re.fullmatch(r"C[0-9]+", str(row.get("productCode")))
            and row.get("brandName")
            and row.get("productModel")
        ]

    def board(self, payload: dict) -> dict:
        """读取 PCB 在线计价结果。

        Args:
            payload: 已核对板数和尺寸的工艺参数。

        Returns:
            原始费用分项和网络支付总金额。

        Raises:
            ValueError: 返回格式与国内 PCB 报价不符。
        """
        data = self._post(PCB, payload)
        if not isinstance(data, dict):
            raise ValueError("嘉立创 PCB 报价格式无效。")
        return data


def pcb_price(spec: Path) -> dict:
    """按嘉立创工艺参数 JSON 在线查询 PCB 费用，长宽为厘米，板厚为毫米。

    Args:
        spec: 含 orderTechnical 工艺信息的国内 PCB 计价请求文件。

    Returns:
        人民币整批支付总额、工艺费用、追踪编号和报价时间。

    Raises:
        ValueError: 工艺参数缺项或接口金额无效。
    """
    payload = json.loads(spec.read_text(encoding="utf-8-sig"))
    tech = payload.get("orderTechnical") if isinstance(payload, dict) else None
    if (
        not isinstance(tech, dict)
        or not {
            "plateType",
            "stencilLayer",
            "stencilLength",
            "stencilWidth",
            "stencilCounts",
            "stencilPly",
            "cuprumThickness",
            "testProduct",
        }
        <= tech.keys()
    ):
        raise ValueError("缺少 PCB 必填工艺参数，请核对 orderTechnical。")
    quantity = tech["stencilCounts"]
    if type(quantity) is not int or quantity <= 0:
        raise ValueError("PCB 计价板数须为正整数。")
    for key in ("stencilLength", "stencilWidth", "stencilPly", "cuprumThickness"):
        value = tech[key]
        if type(value) not in (int, float) or not 0 < value < float("inf"):
            raise ValueError(f"PCB 工艺参数 {key} 须为正数。")
    if str(tech["stencilLayer"]) not in {"1", *map(str, range(2, 33, 2))}:
        raise ValueError("请核对 PCB 计价层数。")
    if any(round(tech[key], 2) != tech[key] for key in ("stencilLength", "stencilWidth")):
        raise ValueError("PCB 长宽单位为厘米，最多保留两位小数。")
    if type(tech["plateType"]) is not int or tech["plateType"] not in (1, 2, 4, 5, 6, 7):
        raise ValueError("请核对 PCB 板材类型。")
    if not isinstance(tech["testProduct"], str) or not tech["testProduct"].strip():
        raise ValueError("请填写 PCB 飞针测试方式。")
    with httpx.Client(timeout=20) as http:
        client = JlcClient(http)
        result = client.board(payload)
    total = result.get("internetPayTotalMoney")
    if total is not None and (
        type(total) not in (int, Decimal) or not Decimal(total).is_finite() or total < 0
    ):
        raise ValueError("嘉立创返回的 PCB 金额无效。")
    return {
        "status": "pass" if total is not None else "missing",
        "currency": "CNY",
        "quantity": quantity,
        "total": str(total) if total is not None else None,
        "captured": datetime.now(UTC).isoformat(),
        "source": HOST + PCB,
        "order_technical": tech,
        "traces": client.traces,
        "charges": json.loads(json.dumps(result, default=str)),
    }
