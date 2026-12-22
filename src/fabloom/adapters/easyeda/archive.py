"""解析专业版归档和原生目录，核对实例和焊盘。"""

import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from .netlist import Page, compare_board


def read_archive(path: Path, page: Page, *, verify_contents: bool = False) -> dict[str, dict]:
    """读取专业版归档中指定页面的器件属性、焊盘、文字和过孔。

    Args:
        path: 在官方编辑器保存并导出的 .epro2 归档。
        page: 目标原理图页和可选 PCB 的编号。
        verify_contents: 改版归档时校验所有压缩成员，普通回读只检查用到的文件。

    Returns:
        按原生类型和图元编号组织的记录及器件库订货编号。

    Raises:
        ValueError: 工程归档损坏、文档不唯一或记录格式不受支持。
    """
    try:
        with ZipFile(path) as files:
            if verify_contents and files.testzip():
                raise ValueError("专业版归档的文件校验失败。")
            entries = [name for name in files.namelist() if name.endswith(".epru")]
            if len(entries) != 1 or not json.loads(files.read("project2.json"))["title"]:
                raise ValueError("需要导出包含单个工程的专业版归档。")
            with files.open(entries[0]) as stream:
                return _records(stream, page)
    except (
        BadZipFile,
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        json.JSONDecodeError,
    ) as exc:
        raise ValueError("专业版归档损坏或原生字段不完整。") from exc


def _records(lines: Iterable[bytes], page: Page) -> dict[str, dict]:
    """按文档编号合并原生记录，支持单页与多页原理图并保留删除顺序。

    Args:
        lines: 归档或原生文档的 UTF-8 记录流。
        page: 目标图页清单和关联板号。

    Returns:
        按文档类型及图元编号分组的有效记录，同时保留逐页原理图记录。

    Raises:
        ValueError: 文档编号缺失、重复或图元损坏。
    """
    sheet_ids = page.sheet_ids()
    sheet_set = set(sheet_ids)
    multi_sheet = len(sheet_ids) > 1
    found_sheets: set[str] = set()
    found_board = False
    records: dict[str, dict] = defaultdict(dict)
    kind = uid = ""
    tracked = {
        "ATTR",
        "COMPONENT",
        "PAD",
        "PAD_NET",
        "TEXT",
        "STRING",
        "VIA",
        "POLY",
        "LINE",
        "ARC",
        "LAYER",
        "LAYER_PHYS",
        "POUR",
        "POURED",
        "RECT",
        "WIRE",
    }
    for line in lines:
        if not line.strip():
            continue
        key, separator, tail = line.decode("utf-8-sig").strip().partition("||")
        if not separator:
            raise ValueError("归档记录缺少字段分隔符。")
        header = json.loads(key)
        tag = header["type"]
        payload = tail.removesuffix("|")
        if tag == "DOCHEAD":
            document = json.loads(payload)
            kind, uid = document["docType"], document["uuid"]
            if kind == "SCH_PAGE" and uid in sheet_set:
                if uid in found_sheets:
                    raise ValueError(f"归档中的 SCH_PAGE 文档编号重复 {uid}。")
                found_sheets.add(uid)
            elif kind == "PCB" and page.board and uid == page.board:
                if found_board:
                    raise ValueError("归档中的 PCB 文档编号重复。")
                found_board = True
                records["PCB.DOCHEAD"] = document
        elif kind == "FOOTPRINT" and tag == "PAD":
            pads = records[f"pads.{uid}"]
            if payload:
                pads[header["id"]] = json.loads(payload)
            else:
                pads.pop(header["id"], None)
        elif kind == "DEVICE" and tag == "META":
            if payload:
                records["devices"][uid] = (
                    json.loads(payload).get("attributes", {}).get("Supplier Part")
                )
            else:
                records["devices"].pop(uid, None)
        elif (
            (kind == "SCH_PAGE" and uid in sheet_set)
            or (kind == "PCB" and page.board and uid == page.board)
        ) and (tag in tracked or kind == "PCB"):
            if tag not in tracked:
                # 未识别的走线仍要参与删除和覆盖，避免按残缺的路径计算总长。
                unknown = records["PCB.UNKNOWN_TRACE"]
                entry = (tag, header.get("id"))
                unknown.pop(entry, None)
                if payload:
                    item = json.loads(payload)
                    if (
                        isinstance(item, dict)
                        and "netName" in item
                        and ("startX" in item or "endX" in item or "TRACK" in tag or "TRACE" in tag)
                    ):
                        unknown[entry] = item
                continue
            identifier = header["id"]
            if not isinstance(identifier, str) or not identifier:
                raise ValueError(f"无效的 {tag} 记录。")
            merged_id = f"{uid}:{identifier}" if kind == "SCH_PAGE" and multi_sheet else identifier
            bucket = records[f"{kind}.{tag}"]
            sheet_bucket = records[f"SCH_SHEET.{uid}.{tag}"] if kind == "SCH_PAGE" else None
            # 空载荷是已删除图元，末条记录允许省略结束分隔符。
            if not payload:
                bucket.pop(merged_id, None)
                if sheet_bucket is not None:
                    sheet_bucket.pop(identifier, None)
                continue
            row = json.loads(payload)
            if not isinstance(row, dict):
                raise ValueError(f"无效的 {tag} 记录。")
            if sheet_bucket is not None:
                sheet_bucket[identifier] = row
            if kind == "SCH_PAGE" and multi_sheet and tag == "ATTR" and "parentId" in row:
                merged_row = dict(row, parentId=f"{uid}:{row['parentId']}")
                bucket[merged_id] = merged_row
            else:
                bucket[merged_id] = row
    if found_sheets != sheet_set or (page.board and not found_board):
        raise ValueError("归档与清单中的原理图页或 PCB 编号不符。")
    return records


def archive_components(records: dict[str, dict], kind: str) -> dict:
    """合并归档中指定文档的器件属性，保留每个同号焊盘的网络。

    Args:
        records: 已定位的原生记录。
        kind: SCH_PAGE 或 PCB。

    Returns:
        供实例比对使用的原理图器件或封装清单。

    Raises:
        ValueError: 焊盘缺少父器件、图元字段缺失或位号重复。
    """
    return index_components(records, kind).native


@dataclass
class ComponentIndex:
    """单个文档的实例与属性索引。

    Attributes:
        native: 供逐实例和逐焊盘核对的原生器件清单。
        attributes: 图元编号到属性表的映射，供封装定位使用。
    """

    native: dict
    attributes: dict[str, dict]


def index_components(records: dict[str, dict], kind: str) -> ComponentIndex:
    """按图元编号归并最终生效的属性和每块实体焊盘。

    Args:
        records: 保存后回读的图元记录。
        kind: SCH_PAGE 或 PCB。

    Returns:
        共享同一批原生记录的实例清单和属性索引。

    Raises:
        ValueError: 器件位号、属性或焊盘绑定无效。
    """
    attributes: dict[str, dict] = defaultdict(dict)
    pads: dict[str, list[dict]] = defaultdict(list)
    parts = []
    refs: set[str] = set()
    try:
        for attr in records[f"{kind}.ATTR"].values():
            attributes[attr["parentId"]][attr["key"]] = attr["value"]
        if kind == "PCB":
            for key, row in records["PCB.PAD_NET"].items():
                tag, parent, number, identifier = json.loads(key)
                if tag != "PAD_NET" or parent not in records["PCB.COMPONENT"]:
                    raise ValueError("归档含未绑定到器件的焊盘。")
                pads[parent].append(
                    {"padNumber": number, "net": row["padNet"], "primitiveId": identifier}
                )
        for key, obj in records[f"{kind}.COMPONENT"].items():
            props = attributes[key]
            ref = props.get("Designator")
            if kind == "SCH_PAGE" and not ref and not props.get("Supplier Part"):
                continue
            if not ref or ref in refs:
                raise ValueError(f"归档中 {kind} 位号缺失或重复 {ref}")
            refs.add(ref)
            parts.append(
                {
                    "designator": ref,
                    "componentType": "part",
                    "supplierId": props.get("Supplier Part")
                    or records["devices"].get(props.get("Device")),
                    "uniqueId": props.get("Unique ID") or obj["attrs"].get("Unique ID"),
                    "pads": pads[key],
                }
            )
    except (KeyError, AttributeError, TypeError) as exc:
        raise ValueError("归档缺少器件属性或焊盘网络。") from exc
    return ComponentIndex({"components": parts}, attributes)


def check_archive(page: Page, records: dict[str, dict], sheet: dict | None = None) -> dict:
    """检查归档位号和实例一致性，显式标记仍需在官方编辑器执行的检查。

    Args:
        page: 逐脚验收预期。
        records: 已定位的文档记录。
        sheet: 可选的独立制造网表，省略时仅验证器件与 PCB。

    Returns:
        归档检查结果和待复核的官方编辑器操作。
    """
    report, _ = inspect_archive(page, records, sheet)
    return report


def inspect_archive(
    page: Page, records: dict[str, dict], sheet: dict | None
) -> tuple[dict, ComponentIndex | None]:
    """核对清单和原生实例，并保留同批 PCB 记录供几何量测。

    Args:
        page: 工程独立验收清单。
        records: 原生文档或归档中的有效记录。
        sheet: 制造网表实例，未导出时为空。

    Returns:
        原生核验报告和可选的 PCB 器件索引。
    """
    actual = archive_components(records, "SCH_PAGE")
    refs = {part["designator"]: part["supplierId"] or None for part in actual["components"]}
    issues = [
        ref
        for ref in sorted(refs.keys() | page.components.keys())
        if ref not in refs or ref not in page.components or refs[ref] != page.components[ref]
    ]
    if sheet is not None:
        instances = {part["designator"]: part["uniqueId"] for part in actual["components"]}
        issues.extend(
            part["designator"]
            for part in sheet["components"]
            if instances.get(part["designator"]) != part["uniqueId"]
        )
    result: dict = {
        "status": "fail" if issues else "manual_review",
        "components": len(refs),
        "issues": issues,
        "drc": {"status": "missing"},
        "manual_review": ["请在官方编辑器执行原生规则检查，逐项复核警告和图面。"],
    }
    pcb = index_components(records, "PCB") if page.board else None
    if pcb is not None:
        board = compare_board(page, actual, pcb.native)
        result["board"] = board
        if board["status"] != "pass":
            result["status"] = board["status"]
    return result, pcb


def native_documents(directory: Path, name: str) -> list[Path]:
    """以原生图页为准选择一组文档，缺少图页时只选同名归档。

    Args:
        directory: 专业版原生工程目录。
        name: 产品名称，独立核验目录时使用制造网表的基本名。

    Returns:
        按路径排序的图页和板文件、单个归档或空列表。
    """
    docs = sorted(
        p for p in directory.rglob("*") if p.suffix in {".esch2", ".epcb2"} and p.is_file()
    )
    if any(path.suffix == ".esch2" for path in docs):
        return docs
    archive = directory / f"{name}.epro2"
    return [archive] if archive.is_file() else []


def export_files(source: Path, name: str) -> list[Path]:
    """优先选取原生目录，缺少图页时使用同名归档。

    Args:
        source: 专业版导出目录。
        name: 工程文件的基本名。

    Returns:
        已存在的制造网表和本轮需要核验的原生文件。
    """
    netlist = source / f"{name}.enet"
    return ([netlist] if netlist.is_file() else []) + native_documents(source, name)


def read_documents(directory: Path, name: str, page: Page) -> dict[str, dict] | None:
    """按工程清单核对选定的原生文档或同名归档。

    Args:
        directory: 同一工程的硬件目录。
        name: 工程或制造网表的基本名。
        page: 需要验收的原理图和板编号。

    Returns:
        原生记录，目录中缺少原生文档时返回空值。

    Raises:
        ValueError: 记录损坏或原生文档编号与工程不符。
    """
    docs = native_documents(directory, name)
    if not docs:
        return None
    if docs[0].suffix == ".epro2":
        return read_archive(docs[0], page)
    try:
        return _records((line for path in docs for line in path.read_bytes().splitlines()), page)
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError("嘉立创原生目录的文档格式无效。") from exc


def project_sources(root: Path, name: str) -> tuple[Path, Path]:
    """定位专业版导出文件和板文件，多文档工程交给清单选择。

    Args:
        root: 产品根目录。
        name: 产品名称，用作导出文件的基本名。

    Returns:
        同名制造网表和工程归档的约定路径。
    """
    base = root.resolve() / "hardware" / name
    return base.with_suffix(".enet"), base.with_suffix(".epro2")


def project_records(
    root: Path, name: str, *, manifest: Path | None = None
) -> tuple[Page, Path, dict[str, dict] | None] | None:
    """按同一份工程清单定位网表和图页，优先读取原生目录。

    Args:
        root: 产品目录。
        name: 产品名称。
        manifest: 读取旧快照时用于定位图页的清单，默认取产品内的清单。

    Returns:
        清单、网表路径和可选的原生记录，未登记清单时返回空值。
    """
    manifest = manifest or root / "contracts/easyeda.json"
    if not manifest.is_file():
        return None
    page = Page.model_validate_json(manifest.read_bytes())
    netlist, _ = project_sources(root, name)
    return page, netlist, read_documents(netlist.parent, name, page)
