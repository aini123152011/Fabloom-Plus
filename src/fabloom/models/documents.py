"""原厂手册、证据引文、参数表和工程内文件路径约定。"""

import re
from pathlib import Path
from typing import Literal

from pydantic import Field, PositiveInt

from ..core import Name, StrictModel


class Document(StrictModel):
    """一个原生位号对应的手册版本。

    Attributes:
        mpn: 原理图中的完整订货型号。
        file: 工程 datasheets 目录中的 PDF 文件名。
        source: 原厂网址或可查证的厂商文档编号。
        revision: 版本页中可检索的版本原文。
        revision_page: 版本所在的 PDF 物理页，默认第一页。
        sha256: 人工确认来源后的文件摘要。
    """

    mpn: Name
    file: Name
    source: Name
    revision: Name
    revision_page: PositiveInt = 1
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Citation(StrictModel):
    """工程约束所引用的参数证据。

    Attributes:
        ref: 手册对应的位号。
        page: 从 1 起算的 PDF 物理页码。
        section: 章节或表格编号。
        parameter: 参数名和适用工况。
        quote: 参数所在的原文片段。
        header: 可复验的参数表表头，提供时严格核对原行及列序。
        reviewed: 是否已人工确认原厂来源、表头、单位和适用条件，默认待核。
    """

    ref: Name
    page: PositiveInt
    section: Name
    parameter: Name
    quote: Name
    header: Name | None = None
    reviewed: bool = False


class ParameterRow(StrictModel):
    """表格中同一工况、同一单位的参数行。

    Attributes:
        label: 数值前的原始参数说明及条件。
        unit: 原表物理单位，统一摄氏度、微和欧姆字符。
        values: 以 min、typ、max 或 value 索引的非空列。
        section: 原页中紧邻表头的章节或表名，单行解析时为空。
    """

    label: Name
    unit: Name
    values: dict[Literal["min", "typ", "max", "value"], float]
    section: str = ""


NUMBER = r"[+−–-]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"
UNIT = r"(?:[pnuµμmkMG]?(?:V|A|W|Ω|Ω|F|Hz|s)|(?:°C|ºC|℃)(?:/W)?|%)"


def unit_name(text: str) -> str:
    """合并同一物理单位的排版变体，保留大小写和倍率。

    Args:
        text: 手册或契约中的单位。

    Returns:
        规范化的单位符号。
    """
    return text.replace("ºC", "°C").replace("℃", "°C").replace("Ω", "Ω").replace("μ", "µ")


def table_columns(header: str) -> list[str]:
    """识别参数表表头中的限定列。

    Args:
        header: 一行合并空白后的原文。

    Returns:
        可可靠拆分的列顺序，复杂表头返回空列表。
    """
    normalized = header.lower().replace("t yp", "typ").replace(".", "")
    match = re.search(r"\b(min (?:typ )?max|value) units?\b", normalized)
    return match[1].split() if match else []


def parameter_row(header: str, quote: str) -> ParameterRow | None:
    """按完整表头切分单行数值，保留缺列的位置。

    Args:
        header: 原始参数表头。
        quote: 同一物理行上的参数名、工况、限定列与单位。

    Returns:
        可确定列序的参数，公式、错列和跨行单位返回空值。
    """
    columns = table_columns(header)
    if not columns:
        return None
    cell = rf"(?:{NUMBER}|[-—–])"
    match = re.fullmatch(rf"(.+?) ((?:{cell} ){{{len(columns)}}})({UNIT})(?: -)?", quote)
    if not match or re.search(rf"(?:^| ){cell}$|[=×*/<>≥≤]$", match[1]):
        return None
    values = {
        name: float(value.replace("−", "-").replace("–", "-"))
        for name, value in zip(columns, match[2].split(), strict=True)
        if value not in {"-", "–", "—"}
    }
    if not values or not re.search(r"[a-zA-Z\u4e00-\u9fff]", match[1]):
        return None
    return ParameterRow.model_validate(
        {"label": match[1], "unit": unit_name(match[3]), "values": values}
    )


def table_rows(lines: list[str]) -> dict[tuple[str, str], ParameterRow]:
    """扫描单页表格，让证据核对与自动提取使用相同的分列规则。

    Args:
        lines: 已规范空白并保留物理行的正文。

    Returns:
        由完整表头和原行索引的参数记录。
    """
    header = section = ""
    rows: dict[tuple[str, str], ParameterRow] = {}
    ambiguous: set[tuple[str, str]] = set()
    for text in lines:
        if table_columns(text):
            header = text
        elif re.match(
            r"^(?:T ?able \d|\d+(?:\.\s*\d+)* [A-Z]|Recommended Operating|Absolute Maximum|"
            r"Electrical (?:Characteristics|Specifications)|绝对最大|推荐工作|电气特性)",
            text,
        ):
            section = text
            header = ""
        elif header and (row := parameter_row(header, text)):
            key = header, text
            if key in rows:
                # 同页不同表可能给出完全相同的数值，页码和引文不足以确定适用条件。
                ambiguous.add(key)
            row.section = section or header
            rows[key] = row
    for key in ambiguous:
        del rows[key]
    return rows


def pdf_path(project: Path, filename: str) -> Path:
    """限定手册读写范围，拒绝路径跳转和外链。

    Args:
        project: 产品目录。
        filename: 单个 PDF 文件名。

    Returns:
        工程手册目录内的绝对文件路径。

    Raises:
        ValueError: 文件名无效或路径指向目录之外。
    """
    folder = project.resolve() / "datasheets"
    path = folder / filename
    if (
        not re.fullmatch(r"[^/\\:]+\.pdf", filename, re.I)
        or folder.resolve() != folder
        or path.resolve() != path
    ):
        raise ValueError("请指定 datasheets 下的单个 PDF 文件名。")
    return path
