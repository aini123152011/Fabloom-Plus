"""检索本地原厂 PDF，按文档指纹、物理页和引文复验参数来源。"""

import os
import re
import tempfile
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from ..models.documents import (
    NUMBER,
    UNIT,
    Citation,
    Document,
    ParameterRow,
    pdf_path,
    table_rows,
)
from ..project import product_at


def read_pdf(data: bytes) -> PdfReader:
    """读取一次性字节快照，保证提取正文和摘要对应同一份文件。

    Args:
        data: PDF 原始内容。

    Returns:
        可按物理页读取的文档。

    Raises:
        ValueError: 数据损坏、加密或无正文页。
    """
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted or not len(reader.pages):
            raise ValueError("需要未加密且有正文页的 PDF。")
        return reader
    except (PyPdfError, KeyError, IndexError, RecursionError) as exc:
        raise ValueError("手册 PDF 无法解析。") from exc


def page_lines(reader: PdfReader, page: int) -> list[str]:
    """按物理页获取文本并保留表格行边界。

    Args:
        reader: 内存中的手册。
        page: 从 1 起算的页码。

    Returns:
        规范化的非空行，扫描页返回空列表。

    Raises:
        ValueError: 页码越界或 PDF 页结构损坏。
    """
    if not 1 <= page <= len(reader.pages):
        raise ValueError(f"第 {page} 页超出手册范围。")
    try:
        lines = reader.pages[page - 1].extract_text().splitlines()
        return [" ".join(line.split()) for line in lines if line.strip()]
    except (PyPdfError, KeyError, IndexError, RecursionError) as exc:
        raise ValueError(f"第 {page} 页文字无法解析。") from exc


def page_text(reader: PdfReader, page: int) -> str:
    """合并提取正文用于跨行检索。

    Args:
        reader: 已打开的手册。
        page: 从一开始的物理页码。

    Returns:
        以空格合并的正文。
    """
    return " ".join(page_lines(reader, page))


def fetch_datasheet(project: Path, url: str, filename: str) -> dict[str, Any]:
    """从指定的原厂 HTTPS 直链下载手册，保留已有文件。

    Args:
        project: 产品根目录。
        url: 人工选定的原厂 PDF 直链。
        filename: 新手册文件名，含 .pdf 后缀。

    Returns:
        来源、页数和待复核的 SHA-256 指纹。

    Raises:
        ValueError: 链接无效、下载失败、超过 64 MiB 或内容无效。
        OSError: 目标已存在或无法保存。
    """
    product_at(project)
    path = pdf_path(project, filename)
    if not url.lower().startswith("https://"):
        raise ValueError("请提供原厂 HTTPS 直链。")
    data = bytearray()
    try:
        with httpx.stream("GET", url, timeout=30) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes(65536):
                data.extend(chunk)
                if len(data) > 64 * 1024**2:
                    raise ValueError("手册超过 64 MiB，请离线核对。")
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise ValueError("下载失败，请核对网络与原厂 PDF 直链。") from exc
    reader = read_pdf(bytes(data))
    path.parent.mkdir(exist_ok=True)
    # 在同一文件系统内以独占方式发布完整快照，避免并发下载覆盖已签认版本。
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp) / "download.pdf"
        stage.write_bytes(data)
        os.link(stage, path)
    return {
        "status": "manual_review",
        "source": url,
        "file": filename,
        "pages": len(reader.pages),
        "sha256": sha256(data).hexdigest(),
    }


def search_datasheets(
    project: Path, query: str, filename: str | None = None, page: int | None = None, limit: int = 20
) -> dict[str, Any]:
    """检索工程手册的型号、引脚或参数，提取原文及候选数值。

    Args:
        project: 产品根目录。
        query: 忽略大小写的关键词，连续空白按一个空格处理。
        filename: 限定手册，默认检索目录内全部 PDF。
        page: 可选的物理页码，从 1 开始。
        limit: 最多返回的片段数，默认 20，最大 100。

    Returns:
        命中页、文件摘要、带单位的数值片段与待人工核对项。

    Raises:
        ValueError: 检索条件或文件名无效。
    """
    term = " ".join(query.split())
    if not term or not 1 <= limit <= 100 or (page is not None and page < 1):
        raise ValueError("须提供关键词、正页码和 1 至 100 的结果限额。")
    files = (
        [filename]
        if filename
        else sorted(
            p.name for p in (project / "datasheets").glob("*") if p.suffix.lower() == ".pdf"
        )
    )
    hits: list[dict] = []
    manual = []
    for name in files:
        path = pdf_path(project, name)
        if not path.is_file():
            return {"status": "missing", "missing": [name], "matches": hits}
        data = path.read_bytes()
        fingerprint = sha256(data).hexdigest()
        try:
            reader = read_pdf(data)
            for number in [page] if page else range(1, len(reader.pages) + 1):
                text = page_text(reader, number)
                if not text:
                    manual.append(f"{name} 第 {number} 页无文本层，需看原图。")
                for match in re.finditer(re.escape(term), text, re.I):
                    snippet = text[max(0, match.start() - 60) : match.end() + 160]
                    quantities = re.findall(rf"{NUMBER}\s*{UNIT}(?![a-zA-Z])", snippet)
                    hits.append(
                        {
                            "file": name,
                            "sha256": fingerprint,
                            "page": number,
                            "quote": snippet,
                            "quantities": quantities,
                        }
                    )
                    if len(hits) == limit:
                        break
                if len(hits) == limit:
                    break
        except ValueError as exc:
            manual.append(f"{name} {exc}")
        if len(hits) == limit:
            break
    return {
        "status": "manual_review" if hits or manual else "missing",
        "matches": hits,
        "manual_review": manual,
        "missing": [] if hits else [f"未检索到 {term}"],
    }


def verify_document(
    project: Path, doc: Document, citations: dict[str, Citation]
) -> dict[str, list[str]]:
    """在冻结的手册版本中核对页码和引用原文。

    Args:
        project: 产品目录。
        doc: 该位号已登记的手册。
        citations: 仅属于这份手册的引文。

    Returns:
        分别列出证据漂移、缺件和仍需人工确认的项目。
    """
    result: dict[str, list[str]] = {"issues": [], "missing": [], "manual_review": []}
    path = pdf_path(project, doc.file)
    if not path.is_file():
        result["missing"].append(doc.file)
        return result
    data = path.read_bytes()
    if sha256(data).hexdigest() != doc.sha256:
        result["issues"].append(f"{doc.file} 手册摘要已变化，请重新核对版本和引文。")
        return result
    try:
        reader = read_pdf(data)
        pages: dict[int, str] = {}
        tables: dict[int, dict[tuple[str, str], ParameterRow]] = {}
        checks: list[tuple[str, int, str, str | None]] = [
            ("版本", doc.revision_page, doc.revision, None)
        ]
        for key, item in citations.items():
            checks.append((key, item.page, item.quote, item.header))
            if not item.reviewed:
                result["manual_review"].append(f"{key} 请核对原厂、表头、单位和工况。")
        for label, page, quote, header in checks:
            if page not in pages:
                lines = page_lines(reader, page)
                pages[page] = " ".join(lines)
                tables[page] = table_rows(lines)
            location = f"{doc.file} 第 {page} 页 {label}"
            if not pages[page]:
                result["manual_review"].append(f"{location} 缺少文本层。")
            elif " ".join(quote.split()) not in pages[page]:
                result["issues"].append(f"{location} 与登记原文不符。")
            elif header:
                row = tables[page].get((header, quote))
                if not row:
                    result["issues"].append(f"{location} 的表头与参数行无法唯一对应。")
                elif (
                    row.section != citations[label].section
                    or row.label != citations[label].parameter
                ):
                    result["issues"].append(f"{location} 的章节或参数名与原表不一致。")
    except ValueError as exc:
        result["issues"].append(f"{doc.file} {exc}")
    return result
