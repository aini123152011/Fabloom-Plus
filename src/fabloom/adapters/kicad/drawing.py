"""用 KiCad 原生 ERC 和网表核对绘图计划。"""

from pathlib import Path

from ...models import Drawing
from . import INSTALL, run
from .read import board_data, native_check, schematic_data


def drawing_files(directory: Path, name: str, sync_board: bool) -> list[Path]:
    """定位按计划保存的 KiCad 工程及其原生文件。

    Args:
        directory: 本次保存的单页工程目录。
        name: 工程文件的共同名称。
        sync_board: 同时导入已同步的板文件。

    Returns:
        项目、图纸和可选板文件的路径。

    Raises:
        ValueError: 指定的工程文件缺失。
    """
    suffixes = [".kicad_pro", ".kicad_sch"]
    if sync_board:
        suffixes.append(".kicad_pcb")
    paths = [directory / (name + suffix) for suffix in suffixes]
    for path in paths:
        if not path.is_file():
            raise ValueError(f"请先在 KiCad 10 中保存 {path.name}，核对 --source 路径。")
    return paths


def check_drawing(sheet: Path, drawing: Drawing, sync_board: bool) -> dict:
    """校验暂存的同名单页原理图和可选同步板。

    Args:
        sheet: 暂存的顶层原理图。
        drawing: 已展开的绘图计划。
        sync_board: 同时验证 PCB 的焊盘网络。

    Returns:
        原生检查、网表和焊盘核验状态。

    Raises:
        ValueError: 版本不符、原生 ERC 失败或回读与计划不符。
    """
    version = run("version")
    if not version.startswith("10."):
        raise ValueError(f"检测到 KiCad {version}。{INSTALL}")
    erc = native_check(sheet)
    if erc["status"] != "pass":
        raise ValueError(f"原生 ERC 失败 {erc['issues']}")
    actual = schematic_data(sheet)
    expected = {name: sorted(pins) for name, pins in drawing.nets.items()}
    # KiCad 按引脚名自动生成未连接网络，名称可能随官方库版本变化。
    floating = {
        net: pins
        for net, pins in actual["nets"].items()
        if net.startswith("unconnected-(") and len(pins) == 1
    }
    if sorted(pins[0] for pins in floating.values()) != sorted(drawing.no_connect):
        raise ValueError(f"未连接引脚与计划不一致 {floating}")
    expected.update(floating)
    parts = {
        p.reference: {
            **p.model_dump(include={"value", "footprint", "symbol"}),
            **{k.lower(): v for k, v in p.properties.items()},
        }
        for p in drawing.parts
        if not p.reference.startswith("#")
    }
    if actual["nets"] != expected or actual["components"] != parts:
        raise ValueError(f"原生回读与计划不一致，实际结果 {actual}")
    if sync_board:
        board = board_data(sheet.with_suffix(".kicad_pcb"))
        if board["pads"] != {pin: net for net, pins in expected.items() for pin in pins}:
            raise ValueError(f"同步后的焊盘与原理图不一致 {board['pads']}")
    return {
        "status": "pass",
        "kicad": version,
        "erc": erc,
        "schematic": actual,
        "board": "verified_pads" if sync_board else "missing",
    }
