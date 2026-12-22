"""登记与当前原生设计绑定的审图资料，复核图片来源和内容。"""

import json
import tempfile
from hashlib import sha256
from pathlib import Path
from typing import Any

from pydantic import Field

from ..adapters import VisualSide
from ..adapters.backend import backend_for
from ..core import StrictModel, digest
from ..core.storage import write_json
from ..project.context import fingerprints, product_at

_TITLES = {
    "schematic": "原理图",
    "front": "PCB 顶面",
    "back": "PCB 底面",
    "inner1": "内层 In1",
    "inner2": "内层 In2",
    "gerber-top": "Gerber 顶层",
    "gerber-bottom": "Gerber 底层",
}
_MAX_IMAGE_BYTES = 4 * 1024 * 1024
_MAX_VISUALS = 12
_PNG_HEADER = b"\x89PNG\r\n\x1a\n"


class _Image(StrictModel):
    """审图清单中的一张原始图片。

    Attributes:
        path: 相对于工程的 PNG 路径。
        sha256: 渲染或确认时的文件摘要。
        sheet: 原理图页标识。
        zone: 分区名。
        bounds_mm: 分区框的左、上、右、下坐标，单位毫米。
    """

    path: str
    sha256: str
    sheet: str | None = None
    zone: str | None = None
    bounds_mm: tuple[float, float, float, float] | None = None


class _Manifest(StrictModel):
    """同一次渲染或手工确认的图面清单。

    Attributes:
        revision: 产品版本、原生文件及嘉立创文档选择的联合摘要。
        side: 图面类型。
        region_mm: 手动裁图的左、上、宽、高，单位毫米。
        images: 按页或按区排列的 PNG。
    """

    revision: str
    side: VisualSide
    region_mm: tuple[float, float, float, float] | None = None
    images: list[_Image] = Field(min_length=1)


def _revision(project: Path, gerber: bool = False) -> str:
    """计算原生设计摘要，独立于渲染输出、实测文件及验收报告。

    Args:
        project: 产品根目录。
        gerber: 登记制造预览时额外绑定交付压缩包。

    Returns:
        当前图面依据的 SHA-256。
    """
    product = product_at(project)
    files = fingerprints(project)
    page = project / "contracts/easyeda.json"
    if product.eda == "easyeda" and page.is_file():
        files["contracts/easyeda.json"] = digest(page)
    if gerber:
        files["production/gerber.zip"] = digest(project / "production/gerber.zip")
    inputs = [product.name, product.version, product.eda, files]
    return sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def _image_path(project: Path, side: str, name: str) -> Path:
    """限制图面只能来自指定板面或图页对应的审图目录。

    Args:
        project: 已解析的产品根目录。
        side: 清单声明的图面。
        name: 工程相对路径。

    Returns:
        已校验的本地 PNG 文件路径。

    Raises:
        ValueError: 路径越界或与图面不符。
    """
    path = project / name
    if (
        path.resolve() != path
        or Path(name).is_absolute()
        or path.suffix != ".png"
        or not (
            path == project / "audit" / f"{side}.png"
            or path.parent == project / "audit/revision" / side
            or (
                path.parent.parent == project / "audit/renders"
                and path.parent.name.startswith(f"{side}-")
            )
        )
    ):
        raise ValueError("审图路径与图面不符。")
    return path


def render_design(
    project: Path,
    side: VisualSide = "schematic",
    region: list[float] | None = None,
    zones: bool = False,
    confirm_export: bool = False,
    *,
    output: Path | None = None,
) -> dict[str, Any]:
    """导出 KiCad 图面或登记已人工核实来源的 PNG。

    Args:
        project: 产品根目录。
        side: 原理图、板面、内层或 Gerber 预览。
        region: 相对图幅的左、上、宽、高，单位毫米。
        zones: 按原理图分区裁图，嘉立创仅列出分区。
        confirm_export: 确认手工导出的整图来自当前版本。
        output: 改版时指定的暂存图面目录，默认由适配器分配。

    Returns:
        图片路径、可选清单及人工复核状态。

    Raises:
        ValueError: 参数组合无效、图面来源异常或导出期间版本变化。
    """
    project = project.resolve()
    product = product_at(project)
    backend = backend_for(project, product.name, product.eda)
    gerber = side in ("gerber-top", "gerber-bottom")
    if zones and (region is not None or side != "schematic"):
        raise ValueError("--zones 仅适用于原理图，不能与 --region 同时使用。")
    if gerber and not (project / "production/gerber.zip").is_file():
        return {"status": "missing", "reason": "请先提供 production/gerber.zip。"}
    before = _revision(project, gerber)
    if confirm_export:
        if region is not None or zones:
            raise ValueError("--confirm-export 仅登记手工导出的整张图面。")
        image = _image_path(project, side, f"audit/{side}.png")
        if not image.is_file():
            return {"status": "missing", "reason": f"请先导出 {image.name}。"}
        if not gerber and not backend.has_document(side == "schematic"):
            return {"status": "missing", "reason": "请先保存该图面的原生文档和所需清单。"}
        result: dict[str, Any] = {"status": "manual_review", "images": [str(image)]}
    elif side == "gerber-top" or side == "gerber-bottom":
        raise ValueError("核对 Gerber 预览来源后请使用 --confirm-export。")
    else:
        result = backend.render(side, region, zones, output=output)
        if result["status"] == "missing" or product.eda == "easyeda":
            return result
    images = []
    zone_map = {zone["image"]: zone for zone in result.get("zones", [])}
    for filename in result["images"]:
        relative = Path(filename).relative_to(project).as_posix()
        path = _image_path(project, side, relative)
        raw = path.read_bytes()
        if not raw.startswith(_PNG_HEADER):
            raise ValueError(f"PNG 格式无效 {relative}")
        zone = zone_map.get(filename, {})
        images.append(
            _Image(
                path=relative,
                sha256=sha256(raw).hexdigest(),
                sheet=zone.get("sheet", path.stem if side == "schematic" else None),
                zone=zone.get("name"),
                bounds_mm=zone.get("bounds"),
            )
        )
    manifest = _Manifest.model_validate(
        dict(revision=before, side=side, region_mm=region, images=images)
    )
    folder = project / "audit/visuals"
    if folder.resolve() != folder:
        raise ValueError("审图清单目录超出工程。")
    folder.mkdir(parents=True, exist_ok=True)
    suffix = "-zones" if zones else "-region" if region else ""
    target = folder / f"{side}{suffix}.json"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / target.name
        write_json(staged, manifest.model_dump(exclude_none=True))
        if before != _revision(project, gerber):
            raise ValueError("导出期间原生设计发生变化，请重新导图。")
        staged.replace(target)
    return {**result, "manifest": str(target)}


def verified_images(
    project: Path, *, whole_side: str | None = None
) -> tuple[list[tuple[str, str, bytes]], list[str]]:
    """从当前版本的清单中读取并核验将嵌入报告的同一份字节。

    Args:
        project: 产品根目录。
        whole_side: 仅核对指定整面，省略时按报告顺序读取所有图面及局部图。

    Returns:
        标题、工程相对路径和 PNG 字节组成的列表，以及跳过原因。
    """
    project = project.resolve()
    audit = project / "audit"
    folder = audit / "visuals"
    images: list[tuple[str, str, bytes]] = []
    skipped: list[str] = []
    revisions: dict[bool, str] = {}
    for suffix in ("", "-zones", "-region"):
        for side, title in _TITLES.items():
            if whole_side is not None and (suffix or whole_side != side):
                continue
            path = folder / f"{side}{suffix}.json"
            if not path.is_file():
                if not suffix and (audit / f"{side}.png").is_file():
                    skipped.append(f"{side}.png 未登记，请核对来源后使用 --confirm-export。")
                continue
            try:
                if path.resolve() != path:
                    raise ValueError("清单路径异常。")
                manifest = _Manifest.model_validate_json(path.read_bytes())
                if whole_side is not None and (
                    manifest.region_mm or any(item.zone for item in manifest.images)
                ):
                    skipped.append(f"{path.name} 缺少完整图面。")
                    continue
                gerber = side.startswith("gerber-")
                if gerber not in revisions:
                    revisions[gerber] = _revision(project, gerber)
                if manifest.side != side or manifest.revision != revisions[gerber]:
                    skipped.append(f"{path.name} 与当前图面或版本不符，请重新导图。")
                    continue
                for item in manifest.images:
                    if len(images) >= _MAX_VISUALS:
                        skipped.append(f"报告最多嵌入 {_MAX_VISUALS} 张图。")
                        return images, skipped
                    image = _image_path(project, side, item.path)
                    with image.open("rb") as stream:
                        raw = stream.read(_MAX_IMAGE_BYTES + 1)
                    if (
                        len(raw) > _MAX_IMAGE_BYTES
                        or not raw.startswith(_PNG_HEADER)
                        or sha256(raw).hexdigest() != item.sha256
                    ):
                        skipped.append(f"{item.path} 超过 4 MiB 或内容校验失败。")
                        continue
                    label = [title, item.sheet, item.zone, "局部" if manifest.region_mm else None]
                    images.append((" · ".join(part for part in label if part), item.path, raw))
            except (ValueError, OSError, RuntimeError):
                skipped.append(f"{path.name} 或对应图片无效，请重新导图。")
    return images, skipped
