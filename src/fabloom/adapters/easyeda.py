"""通过 easyeda-agent 读取嘉立创专业版页面并与独立预期逐脚比对。"""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from pydantic import Field

from .kicad.author import Name, StrictModel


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


def run_agent(*args: str) -> bytes:
    """执行一次专业版命令，写入结果不确定时禁止重放。

    Args:
        *args: 逐项传入的原生命令和参数。

    Returns:
        连接器原始输出，导出和文档操作可能返回纯文本。

    Raises:
        ValueError: 工具缺失、超时或返回非零退出码。
    """
    cli = shutil.which("easyeda")
    if not cli:
        raise ValueError("找不到 easyeda-agent 命令。")
    try:
        response = subprocess.run([cli, *args], capture_output=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"嘉立创操作无回执 {args[:2]}，请检查宿主现场。") from exc
    if response.returncode:
        reason = (response.stderr or response.stdout).decode("utf8", errors="replace")[:500]
        raise ValueError(f"嘉立创操作失败 {args[:2]} {reason}")
    return response.stdout


def request(page: Page | None, *args: str) -> dict:
    """请求工程级命令或绑定到确切页面的类型化命令。

    Args:
        page: 目标工程和文档信息。
        *args: CLI 子命令和逐项参数。

    Returns:
        已检查成功标志的原生结果对象。

    Raises:
        ValueError: 工具缺失、超时、连接失败或响应无效。
    """
    location = (
        ["--project", page.project_uuid or page.project, "--doc", page.document] if page else []
    )
    try:
        data = json.loads(run_agent(*args, *location))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("嘉立创专业版响应超时或返回了非 JSON 文本。") from exc
    if not isinstance(data, dict):
        raise ValueError("嘉立创响应必须是带有操作状态的对象。")
    context = data.get("context") or {}
    if (
        page
        and page.project_uuid
        and context.get("projectUuid", page.project_uuid) != page.project_uuid
    ):
        raise ValueError("专业版返回了其他工程的结果，请核对工程编号。")
    if page and context.get("documentUuid", page.document) != page.document:
        raise ValueError("专业版返回了其他文档的结果，请重新选择目标页面。")
    if data.get("ok") is not True or not isinstance(data.get("result"), dict):
        raise ValueError(f"嘉立创操作未成功 {data.get('error', args[:2])}")
    return data["result"]


def invoke(page: Page, *args: str) -> dict:
    """执行具有工程和文档双重定位的命令。

    Args:
        page: 目标原生文档。
        *args: 连接器命令与参数。

    Returns:
        已核对响应作用域的结果。
    """
    return request(page, *args)


def compare_page(page: Page, actual: dict) -> dict[str, Any]:
    """核验原生制造网表，保留多余、缺失和接错的精确位置。

    Args:
        page: 以嘉立创官方库编号表达的独立验收清单。
        actual: `sch read` 的实际结果。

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


def easyeda_check(manifest: Path) -> dict[str, Any]:
    """回读指定专业版原理图、核对网表并运行原生 DRC。

    Args:
        manifest: 含项目、文档、器件和引脚契约的 JSON 文件。

    Returns:
        真实连接、原生检查和几何检查的综合结果。
    """
    target = Page.model_validate_json(manifest.read_bytes())
    # 宿主先通过 sch read 切换到目标页，document.current 只报告当前前台文档。
    actual = invoke(target, "sch", "read")
    if target.project_uuid:
        current = invoke(target, "call", "document.current")
        if (
            current.get("parentProjectUuid") != target.project_uuid
            or current.get("uuid") != target.document
        ):
            raise ValueError("当前原理图与指定的工程和页面不符。")
    result = compare_page(target, actual)
    drc = invoke(target, "sch", "drc", "--json")
    result["drc"] = drc
    result["geometry"] = actual.get("check", {})
    if result["status"] == "pass" and (
        drc.get("passed") is not True or result["geometry"].get("passed") is not True
    ):
        result["status"] = "fail"
    if target.board and result["status"] != "missing":
        locator = target.model_copy(update={"document": target.board})
        parts = invoke(
            locator,
            "call",
            "pcb.components.list",
            "--payload",
            json.dumps({"includePads": True, "includeBBox": True}),
        )
        pcb = compare_board(target, actual, parts)
        current = invoke(locator, "call", "document.current")
        pcb["document"] = current.get("uuid")
        pcb["drc"] = invoke(locator, "call", "pcb.drc.check")
        result["board"] = pcb
        if (
            pcb["drc"].get("passed") is not True
            or current.get("documentType") != "pcb"
            or pcb["document"] != target.board
            or (target.project_uuid and current.get("parentProjectUuid") != target.project_uuid)
            or pcb["drc"].get("binding", {}).get("pcbUuid", target.board) != target.board
        ):
            result["status"] = "fail"
        elif result["status"] == "pass":
            result["status"] = pcb["status"]
    # 宿主的非严格模式允许带警告通过。保留原生结果，并将未决项交给审图者。
    summary = drc.get("summary", {})
    if summary.get("error") or summary.get("fatal"):
        result["status"] = "fail"
    elif result["status"] == "pass" and (summary.get("warn") or summary.get("unknown")):
        result["status"] = "manual_review"
        result["manual_review"] = ["原理图检查含警告或未知项，请逐项复核 drc.violations。"]
    return result
