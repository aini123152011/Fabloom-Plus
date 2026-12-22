"""从 KiCad 或嘉立创专业版的原始 Gerber 核验顶层钢网。"""

from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

from gerbonara import GerberFile
from gerbonara.graphic_objects import Arc, Flash, Line, Region
from gerbonara.utils import MM
from shapely import Polygon, box, union_all
from shapely.errors import GEOSException

from ..models import Anchor, Aperture, Mechanical, StencilArea

# 两种导出器的坐标分辨率均优于 1 µm。这里仅吸收文件取整误差。
TOLERANCE_MM = 0.001


def read_layer(archive: ZipFile, suffixes: tuple[str, ...]) -> GerberFile:
    """按两种导出器的层名读取唯一制造层。

    Args:
        archive: 已打开的制造文件压缩包。
        suffixes: 同一功能层可接受的小写后缀。

    Returns:
        保留单位和极性的原始图元集合。

    Raises:
        ValueError: 目标层不存在、重复或无法解析。
    """
    names = [name for name in archive.namelist() if name.lower().endswith(suffixes)]
    if len(names) != 1:
        raise ValueError(f"需要唯一的 {suffixes} 层，找到 {names}")
    try:
        return GerberFile.from_string(archive.read(names[0]).decode("utf-8-sig"))
    except (SyntaxError, ValueError, KeyError, IndexError, NotImplementedError) as exc:
        raise ValueError(f"无法解析制造层 {names[0]}") from exc


def _matches_shape(obj: Flash | Region, window: Aperture, cx: float, cy: float) -> bool:
    """展开宏和区域，按实际填充轮廓比较，防止包围盒相同的错误开窗通过。

    Args:
        obj: Gerber 中单个焊膏闪绘或闭合区域。
        window: 契约定义的板面开窗。
        cx: 实际包围盒的横向中心，单位毫米。
        cy: 实际包围盒的纵向中心，单位毫米，向上为正。

    Returns:
        轮廓偏差是否在允许范围内。清除极性、孔洞或无效轮廓均失败。
    """
    parts = []
    try:
        for primitive in obj.to_primitives(unit=MM):
            if not primitive.polarity_dark:
                return False
            contour = primitive.to_arc_poly().approximate_arcs(max_error=TOLERANCE_MM / 10)
            part = Polygon(contour.outline)
            if not part.is_valid or part.is_empty:
                return False
            parts.append(part)
        actual = union_all(parts)
    except (GEOSException, ValueError, NotImplementedError):
        return False
    if not isinstance(actual, Polygon) or actual.interiors:
        return False
    if window.outline_mm is not None:
        expected = Polygon([(cx + x, cy - y) for x, y in window.outline_mm])
    else:
        r = window.radius_mm
        dx, dy = window.width_mm / 2 - r, window.height_mm / 2 - r
        expected = box(cx - dx, cy - dy, cx + dx, cy + dy)
        if r:
            expected = expected.buffer(r, quad_segs=64)
    return actual.boundary.hausdorff_distance(expected.boundary) <= TOLERANCE_MM


def check_area(
    paste: GerberFile, anchor: Anchor, area: StencilArea, left: float, top: float
) -> tuple[int, list[str]]:
    """在一个器件区域内逐个匹配开窗轮廓，禁止额外图形。

    Args:
        paste: 顶层焊膏文件。
        anchor: 器件原点相对板框左上角的位置，单位为毫米。
        area: 检查区域和预期开窗。
        left: 板框左边的 Gerber 横坐标，单位为毫米。
        top: 板框上边的 Gerber 纵坐标，单位为毫米。

    Returns:
        区域内的图元数和未通过的几何检查。
    """
    x = left + anchor.x_mm
    y = top - anchor.y_mm
    remaining = list(area.openings)
    count = 0
    issues = []
    for obj in paste.objects:
        (xmin, ymin), (xmax, ymax) = obj.bounding_box(MM)
        if (
            xmax <= x - area.width_mm / 2
            or xmin >= x + area.width_mm / 2
            or ymax <= y - area.height_mm / 2
            or ymin >= y + area.height_mm / 2
        ):
            continue
        count += 1
        if not isinstance(obj, Flash | Region) or not obj.polarity_dark:
            issues.append("区域内存在非开窗图元或清除极性")
            continue
        dx = (xmin + xmax) / 2 - x
        dy = y - (ymin + ymax) / 2
        width, height = xmax - xmin, ymax - ymin
        for expected in remaining:
            if max(
                abs(dx - expected.dx_mm),
                abs(dy - expected.dy_mm),
                abs(width - expected.width_mm),
                abs(height - expected.height_mm),
            ) <= TOLERANCE_MM and _matches_shape(obj, expected, x + dx, y - dy):
                remaining.remove(expected)
                break
        else:
            issues.append(
                f"多余、形状不符或错位的开窗 ({dx:.4f}, {dy:.4f}) mm，{width:.4f} × {height:.4f} mm"
            )
    for missing in remaining:
        issues.append(f"缺少偏移为 ({missing.dx_mm}, {missing.dy_mm}) mm 的开窗")
    return count, issues


def check_stencil(project: Path, archive: Path) -> dict[str, Any]:
    """按机械契约核对顶层钢网的位置、形状、尺寸和禁焊膏区域。

    Args:
        project: 产品根目录。
        archive: KiCad 或嘉立创专业版导出的 Gerber 压缩包。

    Returns:
        逐位号图元数和差异。未声明检查区时返回需要人工复核。
    """
    contract = project / "contracts/mechanical.json"
    if not archive.is_file():
        return {"status": "missing", "reason": "缺少制造层压缩包。"}
    if not contract.is_file():
        return {"status": "manual_review", "reason": "工程未声明钢网检查区域。"}
    size = Mechanical.model_validate_json(contract.read_bytes())
    if not size.stencil:
        return {"status": "manual_review", "reason": "工程未声明钢网检查区域。"}
    if size.width_mm is None or size.height_mm is None:
        return {"status": "missing", "reason": "钢网检查需要板宽和板高。"}
    try:
        with ZipFile(archive) as files:
            outline = read_layer(files, ("-edge_cuts.gbr", ".gko"))
            paste = read_layer(files, ("-f_paste.gbr", ".gtp"))
    except (ValueError, BadZipFile) as exc:
        return {"status": "fail", "issues": [f"制造层无效，{exc}"]}

    # 直角或圆角矩形的边界由中心线端点确定，不能将绘制板框的线宽计入尺寸。
    points = []
    for segment in outline.objects:
        if not isinstance(segment, (Line, Arc)):
            return {"status": "fail", "issues": ["板框含有无法定位的图元。"]}
        for x, y in ((segment.x1, segment.y1), (segment.x2, segment.y2)):
            points.append((MM(x, segment.unit), MM(y, segment.unit)))
    if not points:
        return {"status": "fail", "issues": ["板框为空。"]}
    xs, ys = zip(*points, strict=True)
    left, top = min(xs), max(ys)
    issues = []
    if (
        abs(max(xs) - left - size.width_mm) > TOLERANCE_MM
        or abs(top - min(ys) - size.height_mm) > TOLERANCE_MM
    ):
        issues.append("制造层的板框尺寸与机械契约不符。")
    counts = {}
    for ref, area in size.stencil.items():
        if ref not in size.anchors:
            issues.append(f"{ref} 缺少钢网定位点")
            continue
        counts[ref], errors = check_area(paste, size.anchors[ref], area, left, top)
        issues.extend(f"{ref} {error}" for error in errors)
    return {"status": "fail" if issues else "pass", "counts": counts, "issues": issues}
