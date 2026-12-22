"""从嘉立创官方导出的制造层生成候选改版的双面复核图。"""

import tempfile
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import resvg_py
from gerbonara import LayerStack
from gerbonara.utils import MM


def render_layers(output: Path) -> None:
    """按制造板框范围渲染双面铜、阻焊窗、丝印和钻孔。

    Args:
        output: 含专业版 Gerber 压缩包的工程证据目录。

    Raises:
        ValueError: 缺少必要制造层或无有效板框。
    """
    # 官方制造包还带有说明和飞针数据，逐层识别时仅传入 Gerber 和钻孔文件。
    try:
        with ZipFile(output / "layers.zip") as archive, tempfile.TemporaryDirectory() as tmp:
            for item in archive.infolist():
                name = Path(item.filename).name
                suffix = Path(name).suffix.lower()
                if item.is_dir() or not (
                    suffix.startswith(".g") or suffix in {".drl", ".xln", ".exc"}
                ):
                    continue
                target = Path(tmp) / name
                if target.exists():
                    raise ValueError(f"制造包内存在重名图层 {name}。")
                target.write_bytes(archive.read(item))
            if not any(Path(tmp).iterdir()):
                raise ValueError("制造包缺少 Gerber 和钻孔文件。")
            stack = LayerStack.open_dir(Path(tmp))
    except BadZipFile as exc:
        raise ValueError("制造压缩包损坏。") from exc
    layers = stack.graphic_layers
    if ("mechanical", "outline") not in layers:
        raise ValueError("制造包缺少板框。")
    outline = layers["mechanical", "outline"]
    (left, bottom), (right, top) = outline.bounding_box(MM)
    width, height = right - left, top - bottom
    if width <= 0 or height <= 0:
        raise ValueError("板框尺寸异常。")
    for side, name in (("top", "front"), ("bottom", "back")):
        shapes: list[str] = []
        for layer, fg, bg in (
            ("copper", "#207767", "#082f35"),
            ("mask", "#f1c96e", "#207767"),
            ("silk", "#ffffff", "#207767"),
        ):
            if (side, layer) not in layers:
                if layer == "silk":
                    continue
                raise ValueError(f"缺少 {side} {layer} 制造层。")
            for obj in layers[side, layer].objects:
                shapes.extend(str(p.to_svg(fg=fg, bg=bg)) for p in obj.to_primitives(unit=MM))
        for source in [outline, *stack.drill_layers]:
            color = "#97adc1" if source is outline else "#03090d"
            for obj in source.objects:
                shapes.extend(
                    str(p.to_svg(fg=color, bg="#082f35")) for p in obj.to_primitives(unit=MM)
                )
        x, direction = (-left, 1) if side == "top" else (right, -1)
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-1 -1 {width + 2} {height + 2}">'
            f'<rect width="{width}" height="{height}" fill="#082f35"/>'
            f'<g transform="translate({x} {top}) scale({direction} -1)">'
            + "".join(shapes)
            + "</g></svg>"
        )
        (output / f"{name}.png").write_bytes(resvg_py.svg_to_bytes(svg_string=svg, width=1800))
