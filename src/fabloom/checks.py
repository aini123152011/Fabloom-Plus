"""跨端契约校验、网表连通性、板级布局检查与图面渲染调度。"""

import json
import math
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from .adapters.backend import eda_render
from .adapters.kicad.read import native_check
from .contracts import (
    Anchor,
    Aperture,
    Constraints,
    Hole,
    Mechanical,
    Pin,
    PinMap,
    StencilArea,
    datasheet_inputs,
    mechanical_issues,
    plane_issues,
    registered_constraints,
    registered_documents,
)
from .core import MIL_TO_MM
from .datasheets import verify_document
from .electrical import Report, assignment_issues, check_electrical
from .project import fingerprints, get_project_context, inspect_design, product_at, sources
from .routing import check_routing
from .rules import RULES, get_design_rules
from .schematic_checks import check_schematic_layout

__all__ = [
    "RULES",
    "Anchor",
    "Aperture",
    "Constraints",
    "Hole",
    "Mechanical",
    "Pin",
    "PinMap",
    "StencilArea",
    "bypass_distances",
    "check_connectivity",
    "check_constraints",
    "check_layout",
    "check_schematic_layout",
    "check_tracks",
    "datasheet_inputs",
    "easyeda_report",
    "evaluate_constraints",
    "get_design_rules",
    "mechanical_issues",
    "plane_issues",
    "registered_constraints",
    "registered_documents",
    "render_design",
    "review_design",
    "validate_contracts",
    "verify_sources",
]


def verify_sources(project: Path, spec: Constraints, sheet: dict | None) -> Report:
    """对同一份原生网表核对所有手册和引文。

    Args:
        project: 产品根目录。
        spec: 已解析的约束。
        sheet: 原生原理图，缺失时为空。

    Returns:
        仅含手册诊断的报告，供本次检查的各阶段独立复制。
    """
    report = Report(citations=spec.citations)
    if not sheet:
        report.missing.append("手册核对需要原生原理图。")
    if not spec.documents or not spec.citations:
        report.missing.append("缺少手册或参数证据。")
    for key, item in spec.citations.items():
        if item.ref not in spec.documents:
            report.missing.append(f"{key} 缺少 {item.ref} 的手册。")
    for ref, doc in spec.documents.items():
        component = (sheet or {}).get("components", {}).get(ref, {})
        if not component.get("mpn"):
            report.missing.append(f"{ref} 缺少原生型号。")
        elif component["mpn"] != doc.mpn:
            report.issues.append(f"{ref} 原生型号 {component['mpn']} 与手册登记 {doc.mpn} 不符。")
        citations = {k: v for k, v in spec.citations.items() if v.ref == ref}
        result = verify_document(project, doc, citations)
        report.missing.extend(result["missing"])
        report.issues.extend(result["issues"])
        report.manual_review.extend(result["manual_review"])
    return report


def evaluate_constraints(
    project: Path, contracts: dict, design: dict, scope: str, evidence: Report | None = None
) -> dict[str, Any]:
    """在同一次原生回读上完成参数追溯和约束检查。

    Args:
        project: 产品根目录。
        contracts: 已读取的工程契约。
        design: 保存后回读的原理图和板数据。
        scope: all、electrical 或 routing。
        evidence: 当前回读对应的手册报告，独立调用时即时核验。

    Returns:
        按证据编号可追溯的模型结果、诊断和综合状态。
    """
    spec = Constraints.model_validate(contracts["constraints.json"])
    sheet = design.get("schematic")
    report = evidence.model_copy(deep=True) if evidence else verify_sources(project, spec, sheet)
    if scope != "routing" and spec.electrical and sheet:
        pins = PinMap.model_validate(contracts.get("pinmap.json", {"pins": []}))
        check_electrical(spec.electrical, pins.model_dump()["pins"], sheet, report)
    if scope != "electrical" and spec.routing:
        if board := design.get("board"):
            check_routing(spec.routing, board, report)
        else:
            report.missing.append("板级约束需要原生 PCB。")
    if not any(
        section and any(section.model_dump().values())
        for name, section in (("electrical", spec.electrical), ("routing", spec.routing))
        if scope in ("all", name)
    ):
        report.missing.append(f"{scope} 范围缺少可执行约束。")
    return {
        "status": report.status,
        **report.model_dump(mode="json"),
        "documents": spec.model_dump()["documents"],
        "files": design.get("files", {}),
    }


def check_constraints(
    project: Path, scope: Literal["all", "electrical", "routing"] = "all"
) -> dict[str, Any]:
    """核对原厂证据、引脚矩阵、电气预算与板级约束。

    Args:
        project: 产品目录。
        scope: 默认 all 检查所有已声明项目，可限定 electrical 或 routing。

    Returns:
        引文、实布数据、计算裕量和待复核项，未定义约束时返回 missing。
    """
    contracts = get_project_context(project)["contracts"]
    if "constraints.json" not in contracts:
        return {"status": "missing", "missing": ["contracts/constraints.json"]}
    design = inspect_design(project, include_fills=scope != "electrical")
    return evaluate_constraints(project, contracts, design, scope)


def validate_contracts(project: Path) -> dict[str, object]:
    """校验启用模块的契约，检查引脚、电平、安装孔与实际网表。

    Args:
        project: 产品工程目录。

    Returns:
        检查状态、缺失资料、违例和需要人工复核的协议项。
    """
    context = get_project_context(project)
    design = (
        inspect_design(project)
        if {"pinmap.json", "mechanical.json", "constraints.json"} & context["contracts"].keys()
        else {}
    )
    return _contracts(project, context, design)


def _contracts(project: Path, context: dict, design: dict, evidence: Report | None = None) -> dict:
    """在调用方刚回读的原生数据上检查跨端契约。

    Args:
        project: 产品目录。
        context: 本次读取的产品定义和契约。
        design: 同一次采集的网表和板数据。
        evidence: 本次已核验的手册，独立校验时省略。

    Returns:
        契约、引脚和机械检查结果。
    """
    contracts = context["contracts"]
    modules = context["product"]["modules"]
    issues: list[str] = []
    missing: list[str] = []
    manual: list[str] = []
    for module, filename in (
        ("firmware", "pinmap.json"),
        ("enclosure", "mechanical.json"),
        ("software", "protocol.md"),
    ):
        if module in modules and filename not in contracts:
            missing.append(filename)
    if not contracts and not missing:
        missing.append("尚未定义跨端契约")
    extra: dict[str, Any] = {}
    checked_assignments = False
    try:
        if "constraints.json" in contracts:
            spec = Constraints.model_validate(contracts["constraints.json"])
            if spec.electrical or not spec.routing:
                detail = evaluate_constraints(project, contracts, design, "electrical", evidence)
                checked_assignments = spec.electrical is not None and bool(design["schematic"])
                extra["constraints"] = detail
                issues.extend(detail["issues"])
                missing.extend(detail["missing"])
                manual.extend(detail["manual_review"])
        if "pinmap.json" in contracts:
            pins = PinMap.model_validate(contracts["pinmap.json"]).pins
            if not pins:
                missing.append("pinmap.json 的 pins 为空")
            sheet = design["schematic"]
            if not sheet:
                missing.append("原理图")
            if not checked_assignments:
                issues.extend(assignment_issues([p.model_dump() for p in pins], sheet))
        if "mechanical.json" in contracts:
            size = Mechanical.model_validate(contracts["mechanical.json"])
            if size.inner_planes and design["board"]:
                issues.extend(plane_issues(design["board"], size.inner_planes))
            for ref in size.stencil.keys() - size.anchors.keys():
                issues.append(f"{ref} 钢网区域缺少机械定位点")
            if size.width_mm is None or size.height_mm is None:
                missing.append("机械契约板宽或板高")
            else:
                actual = (design["board"] or {}).get("mechanical")
                if not actual:
                    missing.append("PCB 或 Edge.Cuts 板框")
                elif "manual_review" in actual:
                    manual.append(actual["manual_review"])
                else:
                    for ref, anchor in size.anchors.items():
                        location = design["board"]["footprints"].get(ref, {}).get("board_mm")
                        if not location or math.dist(location, (anchor.x_mm, anchor.y_mm)) > 1e-5:
                            issues.append(
                                f"{ref} 板上坐标 {location} 与机械契约 ({anchor.x_mm}, {anchor.y_mm}) mm 不符"
                            )
                issues.extend(mechanical_issues(size, actual))
        if "protocol.md" in contracts:
            if not any(
                line.strip() and not line.startswith("#")
                for line in contracts["protocol.md"].splitlines()
            ):
                missing.append("通信协议正文")
            else:
                manual.append("逐字段复核通信协议与两端实现。")
    except ValidationError as exc:
        issues.extend(f"字段 {err['loc']} 格式无效 ({err['type']})" for err in exc.errors())
    status = "fail" if issues else "missing" if missing else "manual_review" if manual else "pass"
    return {
        "status": status,
        "issues": issues,
        "missing": missing,
        "manual_review": manual,
        **extra,
    }


def check_connectivity(project: Path) -> dict[str, object]:
    """逐引脚比较原理图 XML 网表和实际 PCB 焊盘。

    Args:
        project: 产品根目录。

    Returns:
        引脚数量、缺失焊盘、额外焊盘及网络不一致的明细。
    """
    return _connectivity(inspect_design(project))


def _connectivity(data: dict) -> dict:
    """对比一次回读中的逻辑引脚和物理焊盘。

    Args:
        data: 含原理图及板文件的原生回读。

    Returns:
        连接数量和逐脚差异。
    """
    sheet, board = data["schematic"], data["board"]
    if not sheet or not board or not sheet["nets"]:
        return {"status": "missing", "reason": "需要原理图网表和 PCB 文件。"}
    if "verification" in sheet:
        problems = (
            sheet["verification"]["issues"]
            + sheet.get("instances", [])
            + board["verification"]["issues"]
        )
        return {
            "status": "fail" if problems else "pass",
            "pins": sheet["verification"]["pins"],
            "pads": board["verification"]["pads"],
            "differences": problems,
        }
    pins = {pin: net for net, members in sheet["nets"].items() for pin in members}
    pads = board["pads"]
    differences = [
        {"pin": key, "schematic": pins.get(key), "board": pads.get(key)}
        for key in sorted(pins.keys() | pads.keys())
        if pins.get(key) != pads.get(key)
    ]
    return {
        "status": "fail" if differences else "pass",
        "pins": len(pins),
        "pads": len(pads),
        "differences": differences,
    }


def check_tracks(board: dict, pins: list[Pin]) -> dict:
    """依据原生线段和契约网络检查方向、转角与线宽。

    Args:
        board: 保存后回读的板数据，坐标和宽度均为毫米。
        pins: 带网络角色的引脚契约。

    Returns:
        含规则编号、网络、层、绝对坐标和修正依据的逐项诊断。
    """
    rules = {r["rule_id"]: r["remediation"] for r in RULES}
    roles: dict[str, set[str]] = {}
    for pin in pins:
        roles.setdefault(pin.net, set()).add(pin.role)
    issues = []
    unchecked = set()
    joints: dict[tuple, list[tuple[float, float]]] = {}
    for track in board["tracks"]:
        net, layer = track["net"], track["layer"][0]
        start, end = track["start"], track["end"]
        info = {"net": net, "layer": layer, "start_mm": start, "end_mm": end}
        uses = roles.get(net, set())
        limits = None
        if uses & {"power_trunk", "usb_supply"}:
            limits = (20, 40)
        elif uses and not uses & {"ground", "power"}:
            limits = (6, 8)
        else:
            unchecked.add(net)
        width = track["width"][0]
        if limits and not limits[0] * MIL_TO_MM - 1e-6 <= width <= limits[1] * MIL_TO_MM + 1e-6:
            issues.append(
                {
                    **info,
                    "rule_id": "PCB_TRACK_WIDTH",
                    "width_mm": width,
                    "limits_mil": list(limits),
                }
            )
        if track["mid"]:
            continue
        dx, dy = end[0] - start[0], end[1] - start[1]
        if min(abs(dx), abs(dy), abs(abs(dx) - abs(dy))) > 2e-6:
            issues.append({**info, "rule_id": "PCB_TRACK_ANGLE"})
        joints.setdefault((net, layer, *start), []).append((dx, dy))
        joints.setdefault((net, layer, *end), []).append((-dx, -dy))
    # 焊盘和过孔处可以独立引出多条支路，分支不按普通转角处理。
    terminals = {(v["net"], *v["at"]) for v in board["vias"]}
    for pin, centers in board["pad_centers_mm"].items():
        terminals.update((board["pads"][pin], *center) for center in centers)
    for (net, layer, x, y), directions in joints.items():
        if len(directions) != 2 or (net, x, y) in terminals:
            continue
        (ax, ay), (bx, by) = directions
        if ax * bx + ay * by >= -1e-9:
            issues.append(
                {"rule_id": "PCB_TRACK_ANGLE", "net": net, "layer": layer, "at_mm": [x, y]}
            )
    for issue in issues:
        issue["remediation"] = rules[issue["rule_id"]]
    return {
        "status": "fail" if issues else "pass",
        "issues": issues,
        "width_review": sorted(unchecked),
        "count": len(board["tracks"]),
    }


def bypass_distances(board: dict, pins: list[Pin]) -> list[dict]:
    """量测契约指定的去耦电容与供电脚的最近中心距。

    Args:
        board: 原生板数据中的焊盘、网络和坐标。
        pins: 带可选去耦要求的引脚契约。

    Returns:
        网络、焊盘号、距离、上限与判定，缺坐标时标记 missing。
    """
    results = []
    positions = board["pad_centers_mm"]
    for pin in pins:
        if not pin.bypass_pin:
            continue
        a, b = pin.pin, pin.bypass_pin
        distance = min(
            (math.dist(x, y) for x in positions.get(a, []) for y in positions.get(b, [])),
            default=None,
        )
        state = "missing"
        if distance is not None:
            same_net = board["pads"][a] == board["pads"][b] == pin.net
            separate = a.partition(".")[0] != b.partition(".")[0]
            state = (
                "pass"
                if same_net and separate and distance <= pin.max_distance_mm + 1e-6
                else "fail"
            )
        results.append(
            {
                "rule_id": "PCB_BYPASS_DISTANCE",
                "pin": a,
                "bypass_pin": b,
                "net": pin.net,
                "distance_mm": distance,
                "limit_mm": pin.max_distance_mm,
                "status": state,
            }
        )
    return results


def check_layout(project: Path) -> dict[str, object]:
    """运行原生 DRC、原理图一致性、布线方向、线宽和晶振过孔规则。

    Args:
        project: 含原理图和板文件的产品根目录。

    Returns:
        原生检查、晶振网络判断、视觉复核状态及综合结果。
    """
    sheet, path = sources(project)
    if sheet.suffix != ".enet" and (not sheet.is_file() or not path.is_file()):
        return {"status": "missing", "reason": "原生 DRC 一致性检查需要同名原理图和 PCB。"}
    context = get_project_context(project)
    spec = Constraints.model_validate(context["contracts"].get("constraints.json", {}))
    design = inspect_design(project, include_fills=spec.routing is not None)
    return _layout(project, context, design)


def review_design(project: Path) -> tuple[dict, dict]:
    """共享一次保存后的采集和证据核验，供改版、制造及整机验收使用。

    Args:
        project: 产品目录，每次写入后须重新调用。

    Returns:
        本轮原生回读与契约、连通性、布局报告。

    Raises:
        ValueError: 同轮检查期间工程或手册发生变化。
    """
    context = get_project_context(project)
    raw = context["contracts"].get("constraints.json")
    spec = Constraints.model_validate(raw) if raw is not None else None
    documents = datasheet_inputs(project) if spec else {}
    design = inspect_design(project, include_fills=bool(spec and spec.routing))
    evidence = verify_sources(project, spec, design["schematic"]) if spec else None
    checks = {
        "contracts": _contracts(project, context, design, evidence),
        "connectivity": _connectivity(design),
        "layout": _layout(project, context, design, evidence),
    }
    if (
        design["files"] != context["files"]
        or get_project_context(project) != context
        or (spec and documents != datasheet_inputs(project))
    ):
        raise ValueError("复核期间工程、契约或手册已变化，请重新运行。")
    return design, checks


def _crystal_via_checks(design: dict, pins: list[Pin]) -> list[dict[str, Any]]:
    """按晶振时钟角色核对板上是否存在过孔换层，兼容 KiCad 与嘉立创专业版。

    Args:
        design: 已回读的原理图与板级数据。
        pins: 已解析的引脚契约列表。

    Returns:
        每个晶振网络的过孔计数与通过状态。
    """
    crystal = next(rule for rule in RULES if rule["rule_id"] == "PCB_CRYSTAL_NO_VIA")
    clocks = {p.net for p in pins if p.role == crystal["scope"]}
    results = []
    for net in sorted(clocks):
        count = design["board"]["via_count"].get(net, 0)
        state = "pass" if count <= int(crystal["max_via_count"]) else "fail"
        if net not in design["board"]["pads"].values() or net not in design["schematic"]["nets"]:
            state = "missing"
        results.append({"net": net, "via_count": count, "status": state})
    return results


def _layout(project: Path, context: dict, design: dict, evidence: Report | None = None) -> dict:
    """对本轮板数据执行原生 DRC 和板级规则。

    Args:
        project: 产品根目录。
        context: 本轮产品定义及契约。
        design: 需要参考平面时已含实填铜区的原生回读。
        evidence: 本轮手册报告，独立调用时省略。

    Returns:
        原生检查与工程规则明细。
    """
    if not design["schematic"] or not design["board"]:
        return {"status": "missing", "reason": "原生 DRC 一致性检查需要同名原理图和 PCB。"}
    _, path = sources(project)
    constraints = context["contracts"].get("constraints.json")
    routing = Constraints.model_validate(constraints).routing if constraints is not None else None
    pins = PinMap.model_validate(context["contracts"].get("pinmap.json", {"pins": []})).pins
    results = _crystal_via_checks(design, pins)
    bypass = bypass_distances(design["board"], pins)
    if context["product"]["eda"] == "easyeda":
        drc = easyeda_report(project, "drc")
        statuses = {row["status"] for row in results + bypass} | {drc["status"]}
        return {
            "status": "fail"
            if "fail" in statuses
            else "missing"
            if "missing" in statuses
            else "manual_review",
            "bypass": bypass,
            "crystal": results,
            "drc": drc,
            "manual_review": ["请在嘉立创核对叠层、回流路径与丝印。"],
        }
    drc = native_check(path)
    tracks = check_tracks(design["board"], pins)
    statuses = {r["status"] for r in results + bypass} | {drc["status"], tracks["status"]}
    extra = {}
    if routing:
        detail = evaluate_constraints(project, context["contracts"], design, "routing", evidence)
        statuses.add(detail["status"])
        extra["constraints"] = detail
    if not pins and (
        "pinmap.json" in context["contracts"] or "firmware" in context["product"]["modules"]
    ):
        statuses.add("missing")
    return {
        "status": "fail"
        if "fail" in statuses
        else "missing"
        if "missing" in statuses
        else "manual_review",
        "drc": drc,
        "tracks": tracks,
        "bypass": bypass,
        "crystal": results,
        "scope": "declared" if pins else "missing",
        "visual": "manual_review",
        **extra,
    }


def easyeda_report(project: Path, kind: Literal["erc", "drc"]) -> dict:
    """核对专业版检查结果与本次保存的全部原生文件。

    Args:
        project: 产品工程根目录。
        kind: 原理图 ERC 或 PCB 详细 DRC。

    Returns:
        本次原生检查的错误、警告和飞线摘要。过期、截断和未完成的报告均标记为缺失。
    """
    path = project / "audit/easyeda.json"
    if not path.is_file():
        return {"status": "missing", "reason": "请在嘉立创 EDA 中执行检查并保存原生报告。"}
    data = json.loads(path.read_bytes())
    files = fingerprints(project)
    if not files or not isinstance(data, dict) or data.get("files") != files:
        return {"status": "missing", "reason": "工程已变更，请重新导出网表并执行原生检查。"}
    rows = data.get(kind)
    incomplete = {"status": "missing", "reason": "原生检查未完成或明细不完整。"}
    if kind == "erc":
        if not isinstance(rows, list) or any(
            not isinstance(row, dict) or row.get("type") not in {"warn", "error"} for row in rows
        ):
            return incomplete
        errors = [item for item in rows if item["type"] == "error"]
        return {
            "status": "fail" if errors else "pass",
            "errors": errors,
            "warnings": len(rows) - len(errors),
        }
    rats = data.get("ratlines")
    if (
        not isinstance(rows, dict)
        or rows.get("state") not in {"passed", "failed"}
        or rows.get("failedItems") != 0
        or not isinstance(rows.get("violations"), list)
        or rows.get("totalCount") != len(rows["violations"])
        or not isinstance(rats, dict)
        or rats.get("hasMore") is not False
        or not isinstance(rats.get("items"), list)
        or rats.get("total", len(rats["items"])) != len(rats["items"])
    ):
        return incomplete
    passed = rows["state"] == "passed" and not rows["violations"] and not rats["items"]
    return {
        "status": "pass" if passed else "fail",
        "violations": rows["totalCount"],
        "ratlines": len(rats["items"]),
    }


def render_design(
    project: Path,
    side: Literal["schematic", "front", "back", "inner1", "inner2"] = "schematic",
    region: list[float] | None = None,
    zones: bool = False,
) -> dict[str, object]:
    """把指定图面导出为原生 SVG 和供复核的 PNG，支持按原理图分区自动裁图。

    Args:
        project: 产品根目录。
        side: schematic 为原理图，front 和 back 为顶底面，inner1 和 inner2 为内层。
        region: 图幅相对毫米坐标，依次为左、上、宽、高。
        zones: 为真且 side 为 schematic 时，按原生分区框额外裁剪每个分区的局部高清 PNG。

    Returns:
        图片路径、可选分区裁剪清单与人工复核状态，缺少源文件时返回 missing。
    """
    product = product_at(project)
    return eda_render(project, product.name, product.eda, side, region, zones)
