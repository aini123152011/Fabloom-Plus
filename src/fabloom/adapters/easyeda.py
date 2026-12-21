"""只读核对嘉立创 EDA 专业版导出的制造网表和工程归档。"""

import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from math import cos, hypot, radians, sin
from pathlib import Path
from typing import Any, Self
from zipfile import BadZipFile, ZipFile

from pydantic import Field, model_validator

from ..core import (
    EASYEDA_SCH_UNIT_MM,
    MIL_TO_MM,
    Name,
    StrictModel,
    closed_box,
    segment_dividers,
)

INSTALL = (
    "请从 https://pro.lceda.cn/ 安装嘉立创 EDA 专业版，使用官方 CLI 时将 lceda-pro 加入 PATH。"
)


class Page(StrictModel):
    """定位原生页面并声明器件库的引脚编号。

    Attributes:
        project: 专业版项目名称或唯一编号。
        project_uuid: 可选的原生工程编号，导入同一文档的多个副本时用于精确定位。
        document: 单页原理图的唯一编号，与 documents 二选一或组合使用。
        documents: 多页原理图的唯一编号列表，按页序核验并支持逐页几何分析。
        board: 关联 PCB 编号，省略时仅核验原理图。
        components: 位号到原生供应商编号的映射。
        pins: 位号和脚号到预期网名的映射，空值表示悬空声明。
    """

    project: Name
    project_uuid: Name | None = None
    document: Name | None = None
    documents: list[Name] = []
    board: Name | None = None
    components: dict[Name, Name] = Field(min_length=1)
    pins: dict[Name, Name | None] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_documents(self) -> Self:
        """确认至少声明了一张原理图页且无重复页号。

        Returns:
            通过页号检查的清单。

        Raises:
            ValueError: 缺少原理图页号或存在重复页号。
        """
        sheets = self.sheet_ids()
        if not sheets:
            raise ValueError("请声明 document 或 documents 至少一个原理图页编号。")
        if len(set(self.documents)) != len(self.documents):
            raise ValueError("documents 中存在重复的原理图页编号。")
        return self

    def sheet_ids(self) -> tuple[str, ...]:
        """按声明顺序返回去重后的全部原理图页编号。

        Returns:
            有序的原理图文档编号元组。
        """
        ordered: list[str] = []
        for uid in (self.document, *self.documents):
            if uid and uid not in ordered:
                ordered.append(uid)
        return tuple(ordered)


def compare_page(page: Page, actual: dict) -> dict[str, Any]:
    """核验原生制造网表，保留多余、缺失和接错的精确位置。

    Args:
        page: 以嘉立创官方库编号表达的独立验收清单。
        actual: 专业版导出的制造网表。

    Returns:
        器件数、引脚数、异常位号和网络差异。

    Raises:
        ValueError: 原生返回重复位号或重复脚号。
    """
    if actual.get("netlistAvailable") is not True:
        return {"status": "missing", "reason": "专业版没有返回制造网表。"}
    parts = {}
    pins = {}
    for component in actual["components"]:
        if component["componentType"] != "part":
            continue
        ref = component["designator"]
        if not ref or ref in parts:
            raise ValueError(f"嘉立创位号缺失或重复 {ref}")
        parts[ref] = component.get("supplierId")
        for pin in component["pins"]:
            key = f"{ref}.{pin['number']}"
            if key in pins:
                raise ValueError(f"嘉立创引脚重复 {key}")
            pins[key] = pin.get("net") or None
    issues = []
    comparisons: list[tuple[dict, dict]] = [(page.components, parts), (page.pins, pins)]
    for expected, found in comparisons:
        for key in sorted(expected.keys() | found.keys()):
            if key not in expected or key not in found or expected[key] != found[key]:
                issues.append(
                    {
                        "location": key,
                        "expected": expected.get(key, "未声明"),
                        "actual": found.get(key, "不存在"),
                    }
                )
    return {
        "status": "fail" if issues else "pass",
        "components": len(parts),
        "pins": len(pins),
        "issues": issues,
    }


def compare_board(page: Page, schematic: dict, board: dict) -> dict[str, Any]:
    """独立核对每块实体焊盘和原理图中实例的绑定关系。

    Args:
        page: 专业版预期连接和料号表。
        schematic: 原生原理图制造网表，含实例唯一编号。
        board: 包含焊盘明细的专业版封装列表。

    Returns:
        实际封装数、实体焊盘数、已覆盖的引脚数和逐项异常。

    Raises:
        ValueError: 原生工程中出现重复位号或重复实例编号。
    """
    if (
        board.get("partial")
        or board.get("incomplete")
        or not isinstance(board.get("components"), list)
    ):
        return {"status": "missing", "reason": "专业版 PCB 回读不完整。"}
    identities = {
        c["designator"]: c.get("uniqueId")
        for c in schematic["components"]
        if c["componentType"] == "part"
    }
    if not all(identities.values()) or len(set(identities.values())) != len(identities):
        raise ValueError("原理图缺少唯一的实例编号。")
    refs: set[str] = set()
    covered: set[str] = set()
    issues = []
    total = 0
    for part in board["components"]:
        ref = part["designator"]
        if ref in refs:
            raise ValueError(f"PCB 位号重复 {ref}")
        refs.add(ref)
        if (
            ref not in identities
            or part.get("uniqueId") != identities[ref]
            or part.get("supplierId") != page.components.get(ref)
        ):
            issues.append(f"{ref} 的实例或订货编号与原理图不符")
        if part.get("padFailures") or not isinstance(part.get("pads"), list):
            return {"status": "missing", "reason": f"{ref} 焊盘回读不完整。"}
        # 多个同号散热焊盘各自参与核对，避免后一个焊盘掩盖前一个的错误。
        for pad in part["pads"]:
            if not pad.get("padNumber"):
                if pad.get("net"):
                    issues.append(f"{ref} 未编号焊盘带有网络")
                continue
            key = f"{ref}.{pad['padNumber']}"
            total += 1
            covered.add(key)
            if "net" not in pad or key not in page.pins or (pad["net"] or None) != page.pins[key]:
                issues.append(f"{key} 焊盘 {pad.get('primitiveId', '')} 网络与预期不符")
    issues.extend(f"缺失封装 {key}" for key in sorted(page.components.keys() - refs))
    issues.extend(f"缺失焊盘 {key}" for key in sorted(page.pins.keys() - covered))
    return {
        "status": "fail" if issues else "pass",
        "components": len(refs),
        "pads": total,
        "pins": len(covered),
        "issues": issues,
    }


def read_netlist(path: Path, page: Page) -> dict:
    """将专业版导出的 ENET 2.0 制造网表转换为引脚清单。

    Args:
        path: 官方编辑器导出的 .enet 文件。
        page: 独立验收清单，提供可选的工程编号。

    Returns:
        带实例编号、料号和实际网络的器件清单。

    Raises:
        ValueError: 网表版本、工程、实例编号或引脚数据异常。
    """
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("version") != "2.0.0":
        raise ValueError("请从嘉立创 EDA 专业版导出 ENET 2.0 制造网表。")
    if page.project_uuid and data.get("projectId") != page.project_uuid:
        raise ValueError("制造网表与清单的工程编号不符。")
    parts = []
    try:
        for uid, component in data["components"].items():
            props = component["props"]
            if not uid or props["Unique ID"] != uid:
                raise ValueError("网表实例编号不符。")
            pins = []
            for number, pin in component["pinInfoMap"].items():
                if not number or pin["number"] != number or not isinstance(pin["net"], str):
                    raise ValueError(f"{uid} 的引脚号或网络无效。")
                pins.append({"number": number, "net": pin["net"]})
            parts.append(
                {
                    "componentType": "part",
                    "uniqueId": uid,
                    "designator": props["Designator"],
                    "supplierId": props.get("Supplier Part"),
                    "pins": pins,
                }
            )
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("制造网表缺少原生器件属性或引脚数据。") from exc
    return {"components": parts, "netlistAvailable": True}


def read_archive(path: Path, page: Page) -> dict[str, dict]:
    """读取专业版归档中指定页面的器件属性、焊盘、文字和过孔。

    Args:
        path: 在官方编辑器保存并导出的 .epro2 归档。
        page: 目标原理图页和可选 PCB 的编号。

    Returns:
        按原生类型和图元编号组织的记录及器件库订货编号。

    Raises:
        ValueError: 工程归档损坏、文档不唯一或记录格式不受支持。
    """
    try:
        with ZipFile(path) as files:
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
        "PAD_NET",
        "TEXT",
        "STRING",
        "VIA",
        "POLY",
        "LINE",
        "LAYER",
        "POUR",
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
        ) and tag in tracked:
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
    return {"components": parts}


def check_archive(page: Page, records: dict[str, dict], sheet: dict | None = None) -> dict:
    """检查归档位号和实例一致性，显式标记仍需在官方编辑器执行的检查。

    Args:
        page: 逐脚验收预期。
        records: 已定位的文档记录。
        sheet: 可选的独立制造网表，省略时仅验证器件与 PCB。

    Returns:
        归档检查结果和待复核的官方编辑器操作。
    """
    actual = archive_components(records, "SCH_PAGE")
    refs = {part["designator"]: part["supplierId"] for part in actual["components"]}
    issues = [
        ref
        for ref in sorted(refs.keys() | page.components.keys())
        if refs.get(ref) != page.components.get(ref) or ref not in page.components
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
    if page.board:
        board = compare_board(page, actual, archive_components(records, "PCB"))
        result["board"] = board
        if board["status"] != "pass":
            result["status"] = board["status"]
    return result


def _native_records(directory: Path, page: Page) -> dict[str, dict] | None:
    """按工程清单读取专业版直接保存的原理图和板文件。

    Args:
        directory: 同一工程的硬件目录。
        page: 需要验收的原理图和板编号。

    Returns:
        原生记录，目录中缺少原生文档时返回空值。

    Raises:
        ValueError: 记录损坏或原生文档编号与工程不符。
    """
    docs = sorted(
        p for p in directory.rglob("*") if p.suffix in {".esch2", ".epcb2"} and p.is_file()
    )
    if not docs:
        return None
    try:
        return _records((line for path in docs for line in path.read_bytes().splitlines()), page)
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError("嘉立创原生目录的文档格式无效。") from exc


def easyeda_check(
    manifest: Path, netlist: Path | None = None, archive: Path | None = None
) -> dict[str, Any]:
    """对照专业版导出的原生网表、工程归档与独立清单，逐脚核验。

    Args:
        manifest: 工程、文档、器件和引脚验收清单。
        netlist: 专业版导出的 ENET 2.0 网表。
        archive: 同次保存的 .epro2 工程或包含原生文档的硬件目录。

    Returns:
        器件与引脚差异、逐焊盘检查和原生检查待办。
    """
    target = Page.model_validate_json(manifest.read_bytes())
    if netlist is None or (target.board and archive is None):
        return {
            "status": "missing",
            "install": INSTALL,
            "reason": "请在官方编辑器保存工程，导出 --netlist 文件.enet，核验 PCB 时同时提供 --archive 工程.epro2。",
        }
    actual = read_netlist(netlist, target)
    result = compare_page(target, actual)
    if archive:
        records = (
            _native_records(archive, target) if archive.is_dir() else read_archive(archive, target)
        )
        if records is None:
            return {"status": "missing", "reason": "请保存原生图页和 PCB 后重新导出制造网表。"}
        review = check_archive(target, records, actual)
        result["issues"].extend(review.pop("issues"))
        review.pop("components")
        result.update(review)
        if result["issues"]:
            result["status"] = "fail"
    elif result["status"] == "pass":
        result.update(
            status="manual_review",
            drc={"status": "missing"},
            manual_review=["请在官方编辑器复核原生检查和图面。"],
        )
    return result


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


def _pcb_geometry(records: dict[str, dict], parts: list[dict]) -> dict:
    """按嘉立创的底面镜像和旋转顺序计算板上焊盘位置。

    Args:
        records: 原生文档和封装库记录，长度单位为 mil。
        parts: 已核对位号的 PCB 实例。

    Returns:
        毫米制焊盘中心、板框、封装、过孔和走线记录。复杂板框留给人工测量。
    """
    attrs: dict[str, dict] = defaultdict(dict)
    for attr in records["PCB.ATTR"].values():
        attrs[attr["parentId"]][attr["key"]] = attr["value"]
    centers: dict[str, list[list[float]]] = defaultdict(list)
    footprints = {}
    outlines = [obj["path"] for obj in records["PCB.POLY"].values() if obj["layerId"] == 11]
    mechanical: dict[str, Any] = {"manual_review": "请在嘉立创核对非矩形轮廓和孔位。"}
    origin = None
    if (
        len(outlines) == 1
        and len(outlines[0]) == 7
        and outlines[0][0] == "R"
        and outlines[0][5] == 0
    ):
        _, left, top, width, height, _, radius = outlines[0]
        origin = (left, top)
        mechanical = dict(
            width_mm=round(width * MIL_TO_MM, 5),
            height_mm=round(height * MIL_TO_MM, 5),
            radius_mm=round(radius * MIL_TO_MM, 5),
            round_drills=[],
        )
    for key, obj in records["PCB.COMPONENT"].items():
        ref = attrs[key]["Designator"]
        x, y, angle = obj["x"], obj["y"], radians(obj["angle"])
        footprints[ref] = {
            "layer": obj["layerId"],
            "angle": obj["angle"],
            "origin_mm": [x * MIL_TO_MM, y * MIL_TO_MM],
            "board_mm": [(x - origin[0]) * MIL_TO_MM, (origin[1] - y) * MIL_TO_MM]
            if origin
            else None,
        }
        for pad in records.get(f"pads.{attrs[key].get('Footprint')}", {}).values():
            dx, dy = pad["centerX"], pad["centerY"]
            if obj["layerId"] == 2:
                dy = -dy
            px = x + dx * cos(angle) - dy * sin(angle)
            py = y + dx * sin(angle) + dy * cos(angle)
            centers[f"{ref}.{pad['num']}"].append([px * MIL_TO_MM, py * MIL_TO_MM])
    pads: dict[str, str | None] = {}
    for part in parts:
        for pad in part["pads"]:
            key = f"{part['designator']}.{pad['padNumber']}"
            net = pad["net"] or None
            if key in pads and pads[key] != net:
                raise ValueError(f"同号实体焊盘网络冲突 {key}")
            pads[key] = net
    return {
        "pads": pads,
        "pad_centers_mm": dict(centers),
        "footprints": footprints,
        "mechanical": mechanical,
        "tracks": list(records["PCB.LINE"].values()),
        "vias": list(records["PCB.VIA"].values()),
        "via_count": dict(Counter(v.get("netName", "") for v in records["PCB.VIA"].values())),
        "copper_layers": [
            v["layerId"]
            for v in records["PCB.LAYER"].values()
            if v.get("layerType") in {"TOP", "BOTTOM", "SIGNAL", "PLANE"} and v.get("use")
        ],
        "zones": list(records["PCB.POUR"].values()),
    }


def inspect_project(root: Path, name: str) -> tuple[dict | None, dict | None]:
    """交叉核对独立清单、原生网表和专业版保存的板文件。

    Args:
        root: 产品目录，原生目录优先于同名归档。
        name: 产品名称。

    Returns:
        通用原理图和板数据。缺少对应证据时返回空值。

    Raises:
        ValueError: 原生记录损坏、跨工程混用或引脚实例不匹配。
    """
    spec = root / "contracts/easyeda.json"
    if not spec.is_file():
        return None, None
    page = Page.model_validate_json(spec.read_bytes())
    netlist, archive = project_sources(root, name)
    records = _native_records(netlist.parent, page)
    if records is None and archive.is_file():
        records = read_archive(archive, page)
    sheet = None
    actual = None
    if netlist.is_file():
        actual = read_netlist(netlist, page)
        detail = compare_page(page, actual)
        data = json.loads(netlist.read_bytes())["components"]
        components = {}
        nets: dict[str, list[str]] = defaultdict(list)
        functions = {}
        for uid, obj in data.items():
            props = obj["props"]
            ref = props["Designator"]
            components[ref] = {
                "mpn": props.get("Manufacturer Part"),
                "manufacturer": props.get("Manufacturer"),
                "lcsc": props.get("Supplier Part"),
                "value": props.get("Name"),
                "footprint": props.get("Supplier Footprint"),
                "uid": uid,
            }
            if not props.get("Manufacturer"):
                components[ref].pop("manufacturer")
            for number, pin in obj["pinInfoMap"].items():
                key = f"{ref}.{number}"
                functions[key] = pin.get("name", "")
                if pin["net"]:
                    nets[pin["net"]].append(key)
        sheet = {
            "components": components,
            "nets": dict(nets),
            "functions": functions,
            "verification": detail,
        }
    board = None
    if records:
        review = check_archive(page, records, actual)
        if sheet is not None:
            sheet["instances"] = review["issues"]
        if page.board:
            parts = archive_components(records, "PCB")["components"]
            board = _pcb_geometry(records, parts)
            board["verification"] = review["board"]
    return sheet, board


def _easyeda_style(row: dict[str, Any]) -> str:
    """把嘉立创图形线型归类为虚线或实线。

    Args:
        row: 原生图形记录。

    Returns:
        dashed 表示虚线或点划线，solid 表示实线或默认线型。
    """
    raw = str(row.get("strokeStyle") or "").lower()
    return "dashed" if raw in {"1", "2", "3", "dash", "dashed", "dot", "dash_dot"} else "solid"


def _schematic_sheet(uid: str, records: dict[str, dict]) -> dict[str, Any]:
    """提取单张专业版原理图页中的符号、分区框、分隔线与文本坐标。

    Args:
        uid: 原理图页唯一编号。
        records: 归档或原生文档记录集，原理图单位为 10 mil（0.254 mm）。

    Returns:
        与 KiCad 同构的毫米制单页原理图几何数据。
    """
    scale = EASYEDA_SCH_UNIT_MM
    prefix = f"SCH_SHEET.{uid}"
    attrs: dict[str, dict[str, Any]] = defaultdict(dict)
    for attr in records.get(f"{prefix}.ATTR", {}).values():
        attrs[str(attr.get("parentId", ""))][str(attr.get("key", ""))] = attr.get("value")
    symbols: list[dict[str, Any]] = []
    paper: str | None = None
    title_block: dict[str, Any] | None = None
    for key, obj in records.get(f"{prefix}.COMPONENT", {}).items():
        part_attrs = attrs.get(key, {})
        raw_device = str((obj.get("attrs") or {}).get("DeviceName") or "")
        if "Drawing-Symbol" in raw_device:
            paper = raw_device
            title_block = {
                "visible": str(part_attrs.get("Title Block", "1")).strip() != "0",
                "title": str(
                    part_attrs.get("Name") or part_attrs.get("@Project Name") or ""
                ).strip(),
                "rev": str(part_attrs.get("Version") or "").strip(),
                "date": str(
                    part_attrs.get("@Update Date") or part_attrs.get("@Create Date") or ""
                ).strip(),
                "company": str(part_attrs.get("Company") or "").strip(),
                "author": str(part_attrs.get("Drawed") or "").strip(),
                "reviewer": str(part_attrs.get("Reviewed") or "").strip(),
                "part_number": str(part_attrs.get("Part Number") or "").strip(),
                "sheet_no": str(part_attrs.get("@Page No") or "").strip(),
                "sheet_count": str(part_attrs.get("@Page Count") or "").strip(),
            }
            continue
        ref = str(part_attrs.get("Designator") or "")
        supplier = str(part_attrs.get("Supplier Part") or "")
        name = str(part_attrs.get("Name") or obj.get("partId") or "")
        if not ref and not supplier:
            continue
        is_power = not supplier and (
            ref.startswith("#")
            or not ref
            or any(token in name.upper() for token in ("GND", "VCC", "VDD", "NETFLAG", "POWER"))
        )
        upper = f"{ref} {name}".upper()
        is_ground = is_power and any(
            token in upper for token in ("GND", "VSS", "DGND", "AGND", "PGND")
        )
        symbols.append(
            {
                "ref": ref or name,
                "lib_id": str(obj.get("partId") or name),
                "at": [
                    round(float(obj.get("x", 0.0)) * scale, 3),
                    round(float(obj.get("y", 0.0)) * scale, 3),
                ],
                "angle": float(obj.get("rotation", obj.get("angle", 0.0)) or 0.0),
                "is_power": is_power,
                "is_ground": is_ground,
                "power_role": "ground" if is_ground else ("supply" if is_power else None),
            }
        )
    texts: list[dict[str, Any]] = []
    for tag in ("TEXT", "STRING"):
        for item in records.get(f"{prefix}.{tag}", {}).values():
            value = str(item.get("value") or item.get("text") or "").strip()
            if not value or "x" not in item or "y" not in item:
                continue
            texts.append(
                {
                    "kind": "text",
                    "text": value,
                    "at": [
                        round(float(item["x"]) * scale, 3),
                        round(float(item["y"]) * scale, 3),
                    ],
                }
            )
    boxes: list[dict[str, Any]] = []
    for rect in records.get(f"{prefix}.RECT", {}).values():
        if rect.get("partId"):
            continue
        if all(field in rect for field in ("dotX1", "dotY1", "dotX2", "dotY2")):
            x1, x2 = sorted((float(rect["dotX1"]) * scale, float(rect["dotX2"]) * scale))
            y1, y2 = sorted((float(rect["dotY1"]) * scale, float(rect["dotY2"]) * scale))
        elif all(field in rect for field in ("x", "y", "width", "height")):
            x1 = float(rect["x"]) * scale
            y1 = float(rect["y"]) * scale
            x2 = x1 + float(rect["width"]) * scale
            y2 = y1 + float(rect["height"]) * scale
            x1, x2 = sorted((x1, x2))
            y1, y2 = sorted((y1, y2))
        else:
            continue
        if x2 - x1 >= 25.0 and y2 - y1 >= 18.0:
            boxes.append(
                {
                    "bounds": [round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)],
                    "style": _easyeda_style(rect),
                    "title": None,
                }
            )
    dividers: list[dict[str, Any]] = []
    for poly in records.get(f"{prefix}.POLY", {}).values():
        if poly.get("partId"):
            continue
        raw_pts = poly.get("points") or []
        points = [
            (float(pt["x"]) * scale, float(pt["y"]) * scale)
            for pt in raw_pts
            if isinstance(pt, dict) and "x" in pt and "y" in pt
        ]
        if len(points) < 2:
            continue
        style = _easyeda_style(poly)
        is_closed = bool(poly.get("closed")) or (
            len(points) >= 4
            and hypot(points[0][0] - points[-1][0], points[0][1] - points[-1][1]) <= 1e-3
        )
        if is_closed and len(points) >= 4:
            bounds = closed_box(points)
            if bounds:
                boxes.append({"bounds": bounds, "style": style, "title": None})
            continue
        dividers.extend(segment_dividers(points, style))
    for line in records.get(f"{prefix}.LINE", {}).values():
        # 带 lineGroup 的线段属于电气导线，图形分隔线不归属导线组。
        if line.get("lineGroup") or line.get("partId"):
            continue
        if not all(field in line for field in ("startX", "startY", "endX", "endY")):
            continue
        sx, sy = float(line["startX"]) * scale, float(line["startY"]) * scale
        ex, ey = float(line["endX"]) * scale, float(line["endY"]) * scale
        dividers.extend(segment_dividers([(sx, sy), (ex, ey)], _easyeda_style(line)))
    # 嘉立创原理图纵轴向上，分区标题一般位于框内顶部或框顶边上方。
    for box in boxes:
        x1, y1, x2, y2 = box["bounds"]
        candidates = [
            item
            for item in texts
            if x1 - 5.0 <= item["at"][0] <= x2 and max(y1, y2 - 22.0) <= item["at"][1] <= y2 + 12.0
        ]
        if candidates:
            candidates.sort(key=lambda item: (-item["at"][1], item["at"][0]))
            box["title"] = candidates[0]["text"].splitlines()[0].strip()
    return {
        "name": uid,
        "paper": paper,
        "title_block": title_block,
        "symbols": symbols,
        "boxes": boxes,
        "dividers": dividers,
        "texts": texts,
    }


def schematic_layout(root: Path, name: str) -> dict[str, Any] | None:
    """读取专业版原生原理图或归档中的逐页分区框、分隔线与符号坐标。

    Args:
        root: 产品根目录。
        name: 产品名称。

    Returns:
        与 KiCad 同构的原理图版面结构，缺少清单或原理图时返回空值。
    """
    spec = root / "contracts/easyeda.json"
    if not spec.is_file():
        return None
    page = Page.model_validate_json(spec.read_bytes())
    netlist, archive = project_sources(root, name)
    records = _native_records(netlist.parent, page)
    if records is None and archive.is_file():
        records = read_archive(archive, page)
    if records is None:
        return None
    return {
        "eda": "easyeda",
        "sheets": [_schematic_sheet(uid, records) for uid in page.sheet_ids()],
    }
