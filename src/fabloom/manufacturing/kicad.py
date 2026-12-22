"""从 KiCad 重建装配资料并复核原生制造层。"""

import csv
import io
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from ..adapters.kicad import run
from ..adapters.kicad.read import board_data
from ..models import BoardData
from ..sourcing import Catalog

LAYERS = (
    "F.Cu",
    "B.Cu",
    "F.Mask",
    "B.Mask",
    "F.Paste",
    "B.Paste",
    "F.Silkscreen",
    "B.Silkscreen",
    "Edge.Cuts",
)


def assembly_files(board: Path, stage: Path, data: Catalog) -> int:
    """对照采购位号裁剪装配坐标，保留 KiCad 的角度与坐标原点。

    Args:
        board: 已检查的 PCB。
        stage: 临时导出目录。
        data: 经过位号、厂商和型号比对的采购表。

    Returns:
        需要贴装的器件数量。

    Raises:
        ValueError: 坐标缺件、重复、含未知器件或层名无效。
    """
    path = stage / "positions.csv"
    run(
        "pcb",
        "export",
        "pos",
        "--format",
        "csv",
        "--units",
        "mm",
        "--exclude-dnp",
        "-o",
        path,
        board,
    )
    rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))
    placements = {r["Ref"]: r for r in rows}
    wanted = {ref for offer in data.offers.values() for ref in offer.refs}
    if not wanted or len(placements) != len(rows) or set(placements) - set(data.excluded) != wanted:
        raise ValueError("原生贴片坐标与待采购位号不一致。")
    with (stage / "bom.csv").open("w", encoding="utf-8-sig", newline="") as output:
        table = csv.writer(output)
        table.writerow(["Comment", "Designator", "Footprint", "LCSC Part #", "Manufacturer"])
        for code, offer in data.offers.items():
            if not offer.refs:
                continue
            packages = {placements[ref]["Package"] for ref in offer.refs}
            if len(packages) != 1:
                raise ValueError(f"{code} 使用多个不同封装。")
            table.writerow(
                [offer.mpn, ",".join(offer.refs), packages.pop(), code, offer.manufacturer]
            )
    with (stage / "cpl.csv").open("w", encoding="utf-8-sig", newline="") as output:
        table = csv.writer(output)
        table.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for ref in sorted(wanted):
            row = placements[ref]
            side = row["Side"].lower()
            if side not in ("top", "bottom"):
                raise ValueError(f"{ref} 层名无效。")
            table.writerow(
                [ref, row["PosX"] + "mm", row["PosY"] + "mm", side.capitalize(), row["Rot"]]
            )
    path.unlink()
    return len(wanted)


def fabrication_layers(board: Path | BoardData) -> tuple[str, ...]:
    """根据启用的原生铜层确定制造层，避免漏导内层。

    Args:
        board: 已核验的板数据或单独读取的 PCB 文件路径。

    Returns:
        铜层、阻焊、焊膏、丝印和外形的原生层名称。

    Raises:
        ValueError: 铜层堆叠缺失或超出当前支持的范围。
    """
    data = board_data(board) if isinstance(board, Path) else board
    copper = data["copper_layers"]
    if copper not in (["F.Cu", "B.Cu"], ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]):
        raise ValueError(f"目前仅支持双层和四层 PCB，实际铜层为 {copper}。")
    return (*map(str, copper), *LAYERS[2:])


def check_layers(archive: Path, name: str, layers: tuple[str, ...] = LAYERS) -> list[str]:
    """核对双层或四层板 Gerber 和 Excellon 文件的完整性。

    Args:
        archive: 制造文件压缩包。
        name: 原生 PCB 文件的基本名称。
        layers: 由实际设计读取的制造层，默认双层。

    Returns:
        缺层、文件损坏或重复项的说明。
    """
    expected = {f"{name}-{layer.replace('.', '_')}.gbr" for layer in layers}
    issues = []
    try:
        with ZipFile(archive) as files:
            names = files.namelist()
            if len(names) != len(set(names)) or files.testzip() is not None:
                issues.append("压缩包内有重名文件或校验失败。")
            gerbers = {item for item in names if item.lower().endswith(".gbr")}
            if gerbers != expected:
                issues.append(f"制造层清单差异 {sorted(gerbers ^ expected)}")
            for item in sorted(gerbers):
                content = files.read(item).strip()
                if b"%FS" not in content or not content.endswith(b"M02*"):
                    issues.append(f"Gerber 格式或结束标记异常 {item}")
            drills = [item for item in names if item.lower().endswith(".drl")]
            if not drills:
                issues.append("缺少 Excellon 钻孔文件。")
            for item in drills:
                content = files.read(item).strip()
                if not content.startswith(b"M48") or not content.endswith(b"M30"):
                    issues.append(f"钻孔文件不完整 {item}")
    except BadZipFile:
        issues.append("制造压缩包损坏。")
    return issues
