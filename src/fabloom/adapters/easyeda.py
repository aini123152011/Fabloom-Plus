"""只读核对嘉立创 EDA 专业版导出的制造网表和工程归档。"""

import json
from collections import defaultdict
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

from pydantic import Field

from .kicad.author import Name, StrictModel

INSTALL = (
    "请从 https://pro.lceda.cn/ 安装嘉立创 EDA 专业版，使用官方 CLI 时将 lceda-pro 加入 PATH。"
)


class Page(StrictModel):
    """定位原生页面并声明器件库的引脚编号。

    Attributes:
        project: 专业版项目名称或唯一编号。
        project_uuid: 可选的原生工程编号，导入同一文档的多个副本时用于精确定位。
        document: 原理图页的唯一编号。
        board: 关联 PCB 编号，省略时仅核验原理图。
        components: 位号到原生供应商编号的映射。
        pins: 位号和脚号到预期网名的映射，空值表示悬空声明。
    """

    project: Name
    project_uuid: Name | None = None
    document: Name
    board: Name | None = None
    components: dict[Name, Name] = Field(min_length=1)
    pins: dict[Name, Name | None] = Field(min_length=1)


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
    targets = {"SCH_PAGE": page.document}
    if page.board:
        targets["PCB"] = page.board
    found: set[str] = set()
    records: dict[str, dict] = defaultdict(dict)
    try:
        with ZipFile(path) as files:
            entries = [name for name in files.namelist() if name.endswith(".epru")]
            if len(entries) != 1 or not json.loads(files.read("project2.json"))["title"]:
                raise ValueError("需要导出包含单个工程的专业版归档。")
            kind = uid = ""
            with files.open(entries[0]) as stream:
                for line in stream:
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
                        if kind in targets and targets[kind] == uid:
                            if kind in found:
                                raise ValueError(f"归档中的 {kind} 文档编号重复。")
                            found.add(kind)
                    elif kind == "DEVICE" and tag == "META" and payload:
                        records["devices"][uid] = (
                            json.loads(payload).get("attributes", {}).get("Supplier Part")
                        )
                    elif (
                        kind in targets
                        and targets[kind] == uid
                        and tag in {"ATTR", "COMPONENT", "PAD_NET", "TEXT", "STRING", "VIA"}
                    ):
                        identifier = header["id"]
                        bucket = records[f"{kind}.{tag}"]
                        # 空载荷是已删除图元，末条记录允许省略结束分隔符。
                        if not payload:
                            bucket.pop(identifier, None)
                            continue
                        row = json.loads(payload)
                        if (
                            not isinstance(row, dict)
                            or not isinstance(identifier, str)
                            or not identifier
                        ):
                            raise ValueError(f"无效的 {tag} 记录。")
                        bucket[identifier] = row
    except (
        BadZipFile,
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        json.JSONDecodeError,
    ) as exc:
        raise ValueError("专业版归档损坏或原生字段不完整。") from exc
    if targets.keys() != found:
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


def easyeda_check(
    manifest: Path, netlist: Path | None = None, archive: Path | None = None
) -> dict[str, Any]:
    """对照专业版导出的原生网表、工程归档与独立清单，逐脚核验。

    Args:
        manifest: 工程、文档、器件和引脚验收清单。
        netlist: 专业版导出的 ENET 2.0 网表。
        archive: 同次保存的 .epro2 工程，验收 PCB 时必需。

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
        review = check_archive(target, read_archive(archive, target), actual)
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
