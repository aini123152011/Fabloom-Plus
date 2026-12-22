"""从原厂手册的文本表格提取可追溯的参数与引脚契约草案。"""

import re
from hashlib import sha256
from pathlib import Path
from typing import Any

from ..models import Constraints, PinMap
from ..models.documents import Citation, Document, pdf_path, table_rows
from ..models.electrical import Capability, Electrical
from ..project import inspect_design
from ..project.registry import registered_documents
from .datasheets import page_lines, page_text, read_pdf


def pin_rows(lines: list[str]) -> list[tuple[str, str, str, str]]:
    """识别名称在前及脚号在前的两类引脚表。

    Args:
        lines: 同一物理页的非空文本行。

    Returns:
        各行的物理脚号、符号名、原厂方向和原始引文。并脚逐个保留。
    """
    rows: list[tuple[str, str, str, str]] = []
    mode = ""
    for line in lines:
        if re.match(r"Name (?:No\.|Number) T ?ype\d* Function", line, re.I):
            mode = "name"
        elif re.match(r"Pin (?:No\.? )?Name (?:Comments|Description|Function)", line, re.I):
            mode = "number"
        elif re.match(r"(?:Figure|T ?able) \d|\d+\.\d+ [A-Z]", line):
            mode = ""
        elif mode == "name":
            if match := re.fullmatch(r"([\w+/-]+) (\d+(?:,\d+)*) (I/O/T|I/O|P|I|O) .+", line):
                direction = {"I": "in", "O": "out", "P": ""}.get(match[3], "io")
                rows.extend((pin, match[1], direction, line) for pin in match[2].split(","))
        elif mode == "number":
            if match := re.fullmatch(r"(\d+) ([A-Za-z][\w+/-]*) (.+)", line):
                direction = ""
                for label, value in (("bidirectional", "io"), ("input", "in"), ("output", "out")):
                    if re.search(rf"\b{label}\b", match[3], re.I):
                        direction = value
                        break
                rows.append((match[1], match[2], direction, line))
    return rows


def pin_draft(
    ref: str,
    entries: list[tuple[str, str, str, str]],
    page: int,
    sheet: dict,
    draft: Constraints,
    manual: list[str],
    seen: set[str],
) -> None:
    """仅将手册和已保存符号相符的端点加入待核矩阵。

    Args:
        ref: 原生位号。
        entries: 同页引脚表记录。
        page: PDF 物理页码。
        sheet: 由原生网表导出的符号和功能名。
        draft: 本次内存中的契约草案。
        manual: 需要人工判断的别名、方向或歧义。
        seen: 跨页已出现的物理脚，防止第二个封装覆盖第一个。
    """
    assert draft.electrical is not None
    for number, name, direction, raw in entries:
        pin = f"{ref}.{number}"
        key = f"{ref}_p{page}_pin{number}"
        if pin in seen:
            previous = draft.electrical.pinmux.pop(pin, None)
            if previous:
                del draft.citations[previous.evidence]
            manual.append(f"{pin} 有多行定义，请指定对应封装的页码。")
            continue
        seen.add(pin)
        symbol = sheet["functions"].get(pin, "").removesuffix("_" + number)
        gpio = re.search(r"\bGPIO(\d+)\b", raw)
        native = re.search(r"(?:^|/)(?:GPIO|IO)(\d+)(?:/|$)", symbol)
        if name not in symbol.split("/") or (native and gpio and native[1] != gpio[1]):
            manual.append(f"{pin} 手册为 {name}，原生符号为 {symbol or '未知'}，需核对。")
            continue
        if not direction:
            manual.append(f"{pin} 为电源、地或方向未明的端点，请按原厂定义核对。")
            continue
        # 模组脚的输入输出能力只适用于 GPIO，专用外设的方向需另核 SoC 复用表。
        functions = {"gpio" if gpio else name.lower(): direction}
        draft.citations[key] = Citation(
            ref=ref, page=page, section="Pin assignment", parameter=name, quote=raw
        )
        draft.electrical.pinmux[pin] = Capability.model_validate(
            {
                "symbol": symbol,
                "evidence": key,
                "functions": functions,
                "gpio": int(gpio[1]) if gpio else None,
            }
        )


def extract_datasheet(
    project: Path,
    ref: str,
    pages: str,
    filename: str | None = None,
    revision: str | None = None,
    source: str | None = None,
    revision_page: int = 1,
) -> dict[str, Any]:
    """从指定物理页提取参数表、物理引脚和 GPIO 草案并与原生符号对照。

    Args:
        project: 含原生原理图和手册的产品目录。
        ref: 原生位号，例如 U2。
        pages: 逗号分隔的物理页码，例如 11,21，最多 32 页。
        filename: 新手册的 PDF 文件名，默认使用已登记文件并核对摘要。
        revision: 新手册的版本原文。
        source: 新手册的厂商网址或文档编号。
        revision_page: 新手册的版本页，默认为 1。

    Returns:
        待核契约片段、按参数列提取的数值、原厂功能和待确认项。

    Raises:
        ValueError: 页码、文件、原生型号、版本或摘要不符。
    """
    if not re.fullmatch(r"\d+(?:\s*,\s*\d+){0,31}", pages):
        raise ValueError("请指定 1 至 32 个逗号分隔的物理页码。")
    sheet = inspect_design(project)["schematic"]
    mpn = (sheet or {}).get("components", {}).get(ref, {}).get("mpn")
    if not mpn:
        return {"status": "missing", "missing": [f"{ref} 的原生型号"]}
    document = registered_documents(project).get(ref)
    if filename:
        if not revision or not source:
            raise ValueError("新手册需要同时指定版本原文和厂商来源。")
        data = pdf_path(project, filename).read_bytes()
        document = Document(
            mpn=mpn,
            file=filename,
            source=source,
            revision=revision,
            revision_page=revision_page,
            sha256=sha256(data).hexdigest(),
        )
    else:
        if source or revision or revision_page != 1:
            raise ValueError("请随新版本指定文件名、来源和版本原文。")
        if not document:
            return {"status": "missing", "missing": [f"{ref} 的手册登记或新文件参数"]}
        data = pdf_path(project, document.file).read_bytes()
        if document.mpn != mpn or sha256(data).hexdigest() != document.sha256:
            raise ValueError(f"{ref} 的原生型号或手册摘要已变化。")
    reader = read_pdf(data)
    if " ".join(document.revision.split()) not in page_text(reader, document.revision_page):
        raise ValueError("手册版本与登记原文不符。")
    draft = Constraints(documents={ref: document}, electrical=Electrical())
    manual = ["核对原厂型号、封装、表头和工况后逐条签认，外设复用和启动偏置须另核。"]
    parameters = {}
    seen: set[str] = set()
    for page in dict.fromkeys(map(int, pages.split(","))):
        lines = page_lines(reader, page)
        rows = table_rows(lines)
        pins = pin_rows(lines)
        if not rows and not pins:
            manual.append(f"第 {page} 页未识别可靠表格，请查看原图或跨行表头。")
        for index, ((header, quote), row) in enumerate(rows.items(), 1):
            key = f"{ref}_p{page}_row{index}"
            draft.citations[key] = Citation(
                ref=ref,
                page=page,
                section=row.section,
                parameter=row.label,
                header=header,
                quote=quote,
            )
            parameters[key] = row.model_dump()
        pin_draft(ref, pins, page, sheet, draft, manual, seen)
    assert draft.electrical is not None
    assignments = project / "contracts/pinmap.json"
    if assignments.is_file():
        for pin in PinMap.model_validate_json(assignments.read_text(encoding="utf-8-sig")).pins:
            capability = draft.electrical.pinmux.get(pin.pin)
            if capability and pin.role not in capability.functions:
                manual.append(f"{pin.pin} 的 {pin.role} 需要独立复用依据。")
    return {
        "status": "manual_review" if draft.citations else "missing",
        "draft": draft.model_dump(mode="json", exclude_none=True),
        "parameters": parameters,
        "manual_review": manual,
    }
