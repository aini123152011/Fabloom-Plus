"""专业版页面清单、制造网表及逐引脚比对。"""

import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from typing import Any, Self

from pydantic import Field, model_validator

from ...core import Name, StrictModel
from ...models import SchematicData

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
        components: 位号到原生供应商编号的映射，无采购料号的测试焊盘显式填空值。
        pins: 位号和脚号到预期网名的映射，空值表示悬空声明。
    """

    project: Name
    project_uuid: Name | None = None
    document: Name | None = None
    documents: list[Name] = []
    board: Name | None = None
    components: dict[Name, Name | None] = Field(min_length=1)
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
        parts[ref] = component.get("supplierId") or None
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
            or ref not in page.components
            or (part.get("supplierId") or None) != page.components.get(ref)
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
    actual, _ = parse_netlist(path, page)
    return actual


def _passive(props: dict, pins: dict) -> dict[str, str]:
    """从有明确量纲的专用属性识别两端阻容。

    Args:
        props: ENET 器件原生属性，显示名称可能是模板表达式。
        pins: 含悬空脚在内的全部物理引脚。

    Returns:
        类型及原始标称值，缺少唯一证据时留空。
    """
    if len(pins) != 2:
        return {}
    fields = {
        "Resistance": "R",
        "阻值": "R",
        "电阻值": "R",
        "Capacitance": "C",
        "容值": "C",
        "电容值": "C",
    }
    values = {
        (kind, value.strip())
        for key, kind in fields.items()
        if isinstance(value := props.get(key), str) and value.strip()
    }
    if len(values) != 1:
        return {}
    kind, value = values.pop()
    return {"passive_kind": kind, "value": value}


def parse_netlist(path: Path, page: Page) -> tuple[dict, SchematicData]:
    """从同一份 ENET 同时提取原生实例和通用原理图，保留悬空脚的功能。

    Args:
        path: 专业版导出的制造网表。
        page: 声明工程编号和预期连接的清单。

    Returns:
        逐脚核验用的原生清单，以及包含核验结果的通用原理图。

    Raises:
        ValueError: 原生网表格式、工程编号或器件引脚无效。
    """
    raw = path.read_bytes()
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("version") != "2.0.0":
        raise ValueError("请从嘉立创 EDA 专业版导出 ENET 2.0 制造网表。")
    if page.project_uuid and data.get("projectId") != page.project_uuid:
        raise ValueError("制造网表与清单的工程编号不符。")
    parts = []
    components: dict[str, dict] = {}
    nets: dict[str, list[str]] = defaultdict(list)
    functions = {}
    try:
        for uid, component in data["components"].items():
            props = component["props"]
            if not uid or props["Unique ID"] != uid:
                raise ValueError("网表实例编号不符。")
            ref = props["Designator"]
            if not isinstance(ref, str) or not ref or ref in components:
                raise ValueError(f"嘉立创位号缺失或重复 {ref}")
            components[ref] = {
                "mpn": props.get("Manufacturer Part"),
                "lcsc": props.get("Supplier Part"),
                "value": props.get("Name"),
                "footprint": props.get("Supplier Footprint"),
                "uid": uid,
                **_passive(props, component["pinInfoMap"]),
            }
            if props.get("Manufacturer"):
                components[ref]["manufacturer"] = props["Manufacturer"]
            if props.get("Add into BOM") == "no":
                components[ref]["exclude_from_bom"] = True
                components[ref]["footprint_name"] = props.get("FootprintName")
            pins = []
            for number, pin in component["pinInfoMap"].items():
                if not number or pin["number"] != number or not isinstance(pin["net"], str):
                    raise ValueError(f"{uid} 的引脚号或网络无效。")
                pins.append({"number": number, "net": pin["net"]})
                key = f"{ref}.{number}"
                functions[key] = pin.get("name", "")
                if pin["net"]:
                    nets[pin["net"]].append(key)
            parts.append(
                {
                    "componentType": "part",
                    "uniqueId": uid,
                    "designator": ref,
                    "supplierId": props.get("Supplier Part"),
                    "pins": pins,
                }
            )
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("制造网表缺少原生器件属性或引脚数据。") from exc
    actual = {"components": parts, "netlistAvailable": True}
    return actual, {
        "sha256": sha256(raw).hexdigest(),
        "components": components,
        "nets": dict(nets),
        "functions": functions,
        "verification": compare_page(page, actual),
    }
