"""从已核对的板框和器件定位点生成双件式通风外壳。"""

import argparse
import json
import tempfile
from pathlib import Path

import cadquery as cq

from fabloom.checks import validate_contracts
from fabloom.project import publish_directory


def housing(size: dict) -> dict[str, cq.Workplane]:
    """生成同一装配坐标系内的托盘和压入式上盖。

    Args:
        size: 板框和接口定位点契约，单位为毫米。

    Returns:
        以底壳和上盖命名的两件模型。
    """
    width, height = size["width_mm"], size["height_mm"]
    anchors = size["anchors"]
    wall = 1.6
    clearance = 0.35
    outer = wall + clearance
    # 装配坐标以板左下角为原点。底厚 1.6，托台 1.5，板厚 1.6，元件净高 5.5 mm。
    rim = 10.2

    def block(x: float, y: float, z: float, w: float, h: float, d: float) -> cq.Workplane:
        """创建左下角定位的长方体。

        Args:
            x: 左边坐标。
            y: 下边坐标。
            z: 底面高度。
            w: 宽度。
            h: 深度。
            d: 高度。所有值均以毫米计。

        Returns:
            已定位的实体。
        """
        return cq.Workplane("XY").box(w, h, d, centered=False).translate((x, y, z))

    shell = (
        block(-outer, -outer, 0, width + 2 * outer, height + 2 * outer, rim).edges("|Z").fillet(1.8)
    )
    cavity = block(-clearance, -clearance, wall, width + 2 * clearance, height + 2 * clearance, rim)
    tray = shell.cut(cavity)
    for x in (-clearance, width - 1.5):
        for y in (1.5, height - 6.5):
            tray = tray.union(block(x, y, wall, 1.85, 5, 1.5))
    usb = anchors["J1"]["x_mm"]
    tray = tray.cut(block(usb - 6, -outer - 1, 4.25, 12, outer + 2, 5.0))
    lid = (
        block(-outer, -outer, rim, width + 2 * outer, height + 2 * outer, wall)
        .edges("|Z")
        .fillet(1.8)
    )
    # 短定位唇避开天线、按键和插头。预留每边 0.2 mm 的打印间隙。
    for x in (-0.15, width - 1.05):
        lid = lid.union(block(x, 9, rim - 1.25, 1.2, 10, 1.25))
    for name, diameter in [("SW1", 5.2), ("SW2", 5.2), ("D2", 2.2)]:
        anchor = anchors[name]
        cut = (
            cq.Workplane("XY")
            .center(anchor["x_mm"], height - anchor["y_mm"])
            .circle(diameter / 2)
            .extrude(rim + 3)
        )
        lid = lid.cut(cut)
    sensor = anchors["U3"]
    for delta in (-1.8, 0, 1.8):
        lid = lid.cut(
            block(
                sensor["x_mm"] - 1.85, height - sensor["y_mm"] + delta - 0.45, rim - 1, 4.8, 0.9, 4
            )
        )
    return {"tray": tray, "lid": lid}


def export(destination: Path) -> None:
    """核对实体、相交体积和 STEP 回读后发布可打印文件。

    Args:
        destination: 尚未使用的输出目录。

    Raises:
        ValueError: 契约冲突、模型破损、互相穿透或回读失败。
    """
    root = Path(__file__).resolve().parents[1]
    if validate_contracts(root)["status"] in ("fail", "missing"):
        raise ValueError("需先修正机械契约。")
    models = housing(json.loads((root / "contracts/mechanical.json").read_bytes()))
    if models["tray"].intersect(models["lid"]).val().Volume() > 1e-5:
        raise ValueError("壳体互相穿透。")
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        stage = Path(folder) / "parts"
        stage.mkdir()
        for name, model in models.items():
            if len(model.solids().vals()) != 1 or not model.val().isValid():
                raise ValueError(f"{name} 实体无效")
            step = stage / f"{name}.step"
            cq.exporters.export(model, str(step))
            copy = cq.importers.importStep(str(step))
            if not copy.val().isValid() or abs(copy.val().Volume() - model.val().Volume()) > 0.01:
                raise ValueError("STEP 体积变化")
            printable = model.translate((0, 0, -model.val().BoundingBox().zmin))
            cq.exporters.export(printable, str(stage / f"{name}.stl"))
        publish_directory(stage, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    export(parser.parse_args().output.resolve())
