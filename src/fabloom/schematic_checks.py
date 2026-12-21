"""双 EDA 原生原理图标题栏、分区框、分隔线、分页密度与符号朝向自动审查。"""

import math
import re
from pathlib import Path
from typing import Any

from .adapters.backend import eda_schematic_layout
from .project import product_at

_PLACEHOLDER_COMPANIES = {"嘉立创eda", "lceda", "easyeda", "company", "your company"}


def _boxes_conflict(first: list[float], second: list[float]) -> bool:
    """判断两个分区框是否存在非法交叉重叠，允许合法嵌套外框与贴边对齐。

    Args:
        first: 第一个矩形边界 [x1, y1, x2, y2]。
        second: 第二个矩形边界 [x1, y1, x2, y2]。

    Returns:
        两框正面积相交且互不包含时返回真。
    """
    ax1, ay1, ax2, ay2 = first
    bx1, by1, bx2, by2 = second
    ix = min(ax2, bx2) - max(ax1, bx1)
    iy = min(ay2, by2) - max(ay1, by1)
    if ix <= 1.0 or iy <= 1.0:
        return False
    first_in_second = (
        ax1 >= bx1 - 1e-3 and ay1 >= by1 - 1e-3 and ax2 <= bx2 + 1e-3 and ay2 <= by2 + 1e-3
    )
    second_in_first = (
        bx1 >= ax1 - 1e-3 and by1 >= ay1 - 1e-3 and bx2 <= ax2 + 1e-3 and by2 <= ay2 + 1e-3
    )
    return not (first_in_second or second_in_first)


def _version_matches(rev: str, expected: str) -> bool:
    """判断原理图标题栏版本号是否与产品版本一致。

    Args:
        rev: 图纸标题栏记录的版本字符串，如 0.1.0、v0.1.0 或 V0.1.0 / Rev A。
        expected: product.json 声明的产品版本。

    Returns:
        标题栏版本与产品版本匹配时返回真。
    """
    norm_expected = expected.strip().lower().lstrip("v")
    norm_rev = rev.strip().lower()
    if not norm_expected or not norm_rev:
        return False
    return bool(re.search(rf"(?<![0-9.]){re.escape(norm_expected)}(?![0-9.])", norm_rev))


def _check_title_block(
    name: str,
    title_block: dict[str, Any] | None,
    entity_count: int,
    product_version: str,
    issues: list[str],
    manual: list[str],
) -> None:
    """核对单页原理图标题栏显示状态、必填字段和版本一致性。

    Args:
        name: 原理图页名或唯一标识。
        title_block: 解析出的标题栏字典，缺失时为空值。
        entity_count: 本页非电源实体器件数。
        product_version: product.json 声明的产品版本。
        issues: 违例列表，就地追加。
        manual: 人工复核提示列表，就地追加。
    """
    if title_block is None:
        if entity_count >= 10:
            issues.append(
                f"原理图 {name} 缺少图框标题栏（title_block），无法追溯图名、版本号与制图日期。"
            )
        else:
            manual.append(f"原理图 {name} 未填写图框标题栏，建议补充版本号、日期和图名。")
        return
    if title_block.get("visible") is False:
        issues.append(
            f"原理图 {name} 关闭了图框标题栏（Title Block=0），图面缺少标准版本、日期与页码显示。"
        )
    missing_fields = [
        label
        for key, label in (("title", "图名"), ("rev", "版本号"), ("date", "日期"))
        if not str(title_block.get(key) or "").strip()
    ]
    if missing_fields:
        target = issues if entity_count >= 10 else manual
        target.append(f"原理图 {name} 标题栏缺少{'、'.join(missing_fields)}。")
    rev = str(title_block.get("rev") or "").strip()
    if rev and not _version_matches(rev, product_version):
        issues.append(
            f"原理图 {name} 标题栏版本 {rev!r} 与 product.json 版本 {product_version!r} 不一致。"
        )
    company = str(title_block.get("company") or "").strip()
    if company.lower() in _PLACEHOLDER_COMPANIES:
        manual.append(
            f"原理图 {name} 标题栏单位/公司仍为模板默认值 {company!r}，请更新为实际项目归属。"
        )
    if (
        not str(title_block.get("author") or "").strip()
        or not str(title_block.get("reviewer") or "").strip()
    ):
        manual.append(f"原理图 {name} 标题栏未填全绘制/审核人信息，建议在出图前补齐。")


def _check_sheet_zones(
    name: str,
    entities: list[dict[str, Any]],
    boxes: list[dict[str, Any]],
    dividers: list[dict[str, Any]],
    issues: list[str],
    manual: list[str],
) -> tuple[int, list[str]]:
    """核对单页原理图的分区框存在性、不重叠约束与器件落框比例。

    Args:
        name: 原理图页名。
        entities: 实体符号列表。
        boxes: 识别到的分区矩形框列表。
        dividers: 识别到的主分隔线列表。
        issues: 违例列表，就地追加。
        manual: 人工复核提示列表，就地追加。

    Returns:
        (建议分区数, 框外游离位号列表)。
    """
    recommended = max(2, min(8, math.ceil(len(entities) / 12))) if len(entities) >= 10 else 0
    if len(entities) >= 10 and len(boxes) < 2 and len(dividers) == 0:
        issues.append(
            f"原理图 {name} 包含 {len(entities)} 个实体器件，但未检测到分区框或模块分隔线"
            f"（建议至少划分 {recommended} 个虚线分区框并标明标题）。"
        )
    for index, first in enumerate(boxes):
        for other in boxes[index + 1 :]:
            if _boxes_conflict(first["bounds"], other["bounds"]):
                issues.append(
                    f"原理图 {name} 存在重叠分区框 {first['bounds']} 与 {other['bounds']}。"
                )
    unboxed: list[str] = []
    if boxes:
        for sym in entities:
            sx, sy = sym["at"]
            inside = any(
                bx1 - 1e-3 <= sx <= bx2 + 1e-3 and by1 - 1e-3 <= sy <= by2 + 1e-3
                for bx1, by1, bx2, by2 in (box["bounds"] for box in boxes)
            )
            if not inside:
                unboxed.append(sym["ref"])
        if entities and len(unboxed) / len(entities) > 0.2:
            preview = "、".join(unboxed[:8]) + (" 等" if len(unboxed) > 8 else "")
            issues.append(
                f"原理图 {name} 有 {len(unboxed)}/{len(entities)} 个器件落在分区框之外（{preview}）。"
            )
        elif unboxed:
            manual.append(
                f"原理图 {name} 存在少量框外器件（{', '.join(unboxed[:8])}），请确认是否为独立标注或公共接口。"
            )
        untitled = [box["bounds"] for box in boxes if not box.get("title")]
        if untitled:
            manual.append(
                f"原理图 {name} 有 {len(untitled)} 个分区框未识别到顶部标题文字，请核对模块名称与电气摘要。"
            )
        solid_boxes = [box for box in boxes if box.get("style") != "dashed"]
        if solid_boxes and len(solid_boxes) == len(boxes):
            manual.append(f"原理图 {name} 的分区框均为实线，建议改用虚线边框以区分电气导线。")
    return recommended, unboxed


def _check_texts_and_power(
    name: str,
    texts: list[dict[str, Any]],
    powers: list[dict[str, Any]],
    issues: list[str],
    manual: list[str],
) -> list[dict[str, Any]]:
    """核对单页文本/标签拥挤度和电源/地符号朝向。

    Args:
        name: 原理图页名。
        texts: 文本与标签列表。
        powers: 电源和地符号列表。
        issues: 违例列表，就地追加。
        manual: 人工复核提示列表，就地追加。

    Returns:
        间距过近（< 1.8 mm）的文本冲突对列表。
    """
    crowded: list[dict[str, Any]] = []
    for first_idx, first_text in enumerate(texts):
        for other_text in texts[first_idx + 1 :]:
            dist = math.hypot(
                first_text["at"][0] - other_text["at"][0],
                first_text["at"][1] - other_text["at"][1],
            )
            if 0.05 < dist < 1.8:
                crowded.append(
                    {
                        "first": first_text["text"][:32],
                        "second": other_text["text"][:32],
                        "at": first_text["at"],
                        "distance_mm": round(dist, 3),
                    }
                )
    if crowded:
        manual.append(
            f"原理图 {name} 检测到 {len(crowded)} 处文本或标签间距过近（< 1.8 mm），请放大核对是否压字。"
        )
    inverted_power: list[str] = []
    sideways_power: list[str] = []
    for sym in powers:
        angle = round(sym["angle"]) % 360
        if angle == 180:
            inverted_power.append(f"{sym['ref']}({sym['lib_id']})")
        elif angle in (90, 270):
            sideways_power.append(f"{sym['ref']}({sym['lib_id']})")
    if inverted_power:
        issues.append(f"原理图 {name} 存在倒置电源或地符号：{', '.join(inverted_power[:8])}。")
    if sideways_power:
        manual.append(
            f"原理图 {name} 存在侧向电源或地符号（{', '.join(sideways_power[:8])}），请确认是否符合上电源下地习惯。"
        )
    return crowded


def check_schematic_layout(project: Path) -> dict[str, Any]:
    """检查原生原理图的标题栏版本、分区框、分隔线、器件落框、分页密度、标签拥挤与电源朝向。

    Args:
        project: 产品根目录。

    Returns:
        逐页版面统计、标题栏信息、分区列表、规则违例与人工复核提示。
    """
    product = product_at(project)
    geometry = eda_schematic_layout(project, product.name, product.eda)
    if not geometry or not geometry.get("sheets"):
        return {
            "status": "missing",
            "reason": "缺少可读的原生原理图文件或嘉立创页面清单。",
        }
    issues: list[str] = []
    manual: list[str] = []
    sheet_reports: list[dict[str, Any]] = []
    sheets = geometry["sheets"]
    total_entities = total_boxes = total_dividers = 0
    for sheet in sheets:
        name = sheet["name"]
        entities = [sym for sym in sheet["symbols"] if not sym["is_power"]]
        powers = [sym for sym in sheet["symbols"] if sym["is_power"]]
        boxes = sheet["boxes"]
        dividers = sheet["dividers"]
        texts = sheet["texts"]
        title_block = sheet.get("title_block")
        total_entities += len(entities)
        total_boxes += len(boxes)
        total_dividers += len(dividers)

        _check_title_block(name, title_block, len(entities), product.version, issues, manual)
        recommended, unboxed = _check_sheet_zones(name, entities, boxes, dividers, issues, manual)
        if len(entities) > 45 and len(sheets) == 1:
            manual.append(
                f"单页 {name} 共有 {len(entities)} 个实体器件，建议按功能域拆分为多页原理图以提升可读性。"
            )
        crowded = _check_texts_and_power(name, texts, powers, issues, manual)
        sheet_reports.append(
            {
                "name": name,
                "paper": sheet["paper"],
                "title_block": title_block,
                "entities": len(entities),
                "power_symbols": len(powers),
                "boxes": boxes,
                "dividers": len(dividers),
                "texts": len(texts),
                "unboxed_refs": unboxed,
                "crowded_texts": crowded[:12],
                "recommended_zones": recommended,
            }
        )
    missing = geometry.get("missing", [])
    status = "fail" if issues else "missing" if missing else "manual_review" if manual else "pass"
    return {
        "status": status,
        "eda": geometry["eda"],
        "product_version": product.version,
        "sheet_count": len(sheets),
        "summary": {
            "entities": total_entities,
            "boxes": total_boxes,
            "dividers": total_dividers,
        },
        "sheets": sheet_reports,
        "issues": issues,
        "missing": missing,
        "manual_review": manual,
    }
