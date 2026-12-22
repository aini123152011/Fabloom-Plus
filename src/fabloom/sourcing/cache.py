"""按开放平台应用、渠道和料号集合复用同一批国内报价。"""

import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import httpx

from .providers import JlcClient, Provider, QuoteBatch


def query_prices(
    codes: list[str],
    provider: Provider,
    cache: Path | None,
    max_age_minutes: int,
    since: datetime | None = None,
) -> tuple[QuoteBatch, bool]:
    """查询整批物料，缓存过期或损坏时重新请求，保留原始采集时间。

    Args:
        codes: 待查询的立创编号。
        provider: 商城或贴片渠道。
        cache: 可选缓存目录，省略时始终联网。
        max_age_minutes: 最长可复用分钟数，零表示强制刷新。
        since: 可接受的最早报价时间，须带时区，默认为无限制。

    Returns:
        完整报价和是否命中缓存。

    Raises:
        ValueError: 缓存条件、应用配置或供应商数据无效。
    """
    if max_age_minutes < 0 or (since is not None and since.utcoffset() is None):
        raise ValueError("缓存时长须为非负分钟数，报价时间须注明时区。")
    codes = sorted(set(codes))
    with httpx.Client(timeout=20) as http:
        client = JlcClient(http)
        path = cache / client.cache_name(codes, provider) if cache else None
        if path and max_age_minutes and path.is_file():
            try:
                cached = QuoteBatch.model_validate_json(path.read_bytes())
            except (OSError, ValueError):
                cached = None
            if cached and cached.provider == provider and cached.parts.keys() == set(codes):
                age = datetime.now(UTC) - cached.captured
                if 0 <= age.total_seconds() < max_age_minutes * 60 and (
                    since is None or cached.captured >= since
                ):
                    return cached, True
        batch = client.components(codes, provider)
    if since is not None and batch.captured < since:
        raise ValueError("新报价时间早于工程基准，请核对系统时钟或报价时间。")
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as stage:
            temp = Path(stage) / path.name
            temp.write_text(batch.model_dump_json(), encoding="utf-8")
            os.replace(temp, path)
    return batch, False


def price(
    code: str,
    region: str = "cn",
    provider: Provider = Provider.LCSC,
    cache: Path | None = None,
    max_age_minutes: int = 15,
) -> dict:
    """用嘉立创国内开放平台查询单个 C 编号的分仓库存、封装和人民币阶梯价。

    Args:
        code: 立创编号。
        region: 报价地区，当前支持 cn。
        provider: lcsc 自购或 jlc-smt 代贴。
        cache: 可选缓存目录，默认实时查询。
        max_age_minutes: 启用缓存时的有效分钟数，默认 15，零表示强制刷新。

    Returns:
        物料身份、价格档、可用件数、来源和报价时间，缺价或缺库存时标记待询。

    Raises:
        ValueError: 地区或报价请求无效。
    """
    if region.lower() != "cn":
        raise ValueError("当前嘉立创报价支持国内地区 cn。")
    code = code.strip().upper()
    batch, hit = query_prices([code], provider, cache, max_age_minutes)
    part = batch.parts[code]
    missing = []
    if not part.tiers:
        missing.append(f"{code} 单价")
    if part.stock is None:
        missing.append(f"{code} 库存")
    return {
        "status": "missing" if missing else "pass",
        "code": code,
        "region": "cn",
        "cached": hit,
        **batch.model_dump(mode="json", exclude={"parts"}),
        **part.model_dump(mode="json"),
        "stock": part.stock,
        "missing": missing,
    }
