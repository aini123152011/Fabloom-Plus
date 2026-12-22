"""把原生封装、焊盘位置和制造料号映射到统一的装配坐标。"""

from pathlib import Path
from typing import Any

from ..sourcing import Catalog


def assembly_positions(project: Path, design: dict, production: dict) -> list[dict[str, Any]]:
    """为通过资料复验的制造包生成装配定位表。

    Args:
        project: 含采购清单的工程目录。
        design: 与验收绑定的原生回读。
        production: 同轮制造包复验结果。

    Returns:
        以板框左上角为原点的器件和焊盘坐标，单位为毫米。资料未通过时返回空表。
    """
    board = design.get("board") or {}
    schematic_components = (design.get("schematic") or {}).get("components") or {}
    shape = board.get("mechanical") or {}
    placements = []
    if production.get("data_status", production["status"]) == "pass" and shape.get("width_mm"):
        catalog = Catalog.model_validate_json((project / "sourcing.json").read_bytes())
        pads: dict[str, list[list[float]]] = {}
        for pin, centers in board["pad_centers_mm"].items():
            pads.setdefault(pin.partition(".")[0], []).extend(centers)
        for code, offer in catalog.offers.items():
            for ref in offer.refs:
                fp = board["footprints"].get(ref, {})
                raw_layer = fp.get("layer")
                side = (
                    "F.Cu"
                    if raw_layer in {"F.Cu", 1}
                    else ("B.Cu" if raw_layer in {"B.Cu", 2} else None)
                )
                board_mm = fp.get("board_mm")
                if not board_mm or side is None:
                    raise ValueError(f"{ref} 缺少可定位的板面坐标。")
                comp_meta = schematic_components.get(ref, {})
                if "at" in fp:
                    # KiCad 坐标纵轴向下，仅需将原点换到板框左上角。
                    ref_pads = [
                        [
                            round(x - fp["at"][0] + board_mm[0], 6),
                            round(y - fp["at"][1] + board_mm[1], 6),
                        ]
                        for x, y in pads.get(ref, [])
                    ]
                    angle = fp["at"][2] if len(fp["at"]) > 2 else 0
                else:
                    # 嘉立创原生坐标纵轴向上，转换到板框左上角时纵轴取反。
                    origin_mm = fp.get("origin_mm") or [0.0, 0.0]
                    ref_pads = [
                        [
                            round(x - origin_mm[0] + board_mm[0], 6),
                            round(origin_mm[1] - y + board_mm[1], 6),
                        ]
                        for x, y in pads.get(ref, [])
                    ]
                    angle = fp.get("angle", 0)
                placements.append(
                    {
                        "ref": ref,
                        "code": code,
                        "mpn": offer.mpn,
                        "value": fp.get("value") or comp_meta.get("value") or "",
                        "footprint": fp.get("footprint") or comp_meta.get("footprint") or "",
                        "at": board_mm,
                        "pads": ref_pads,
                        "side": side,
                        "angle": angle,
                    }
                )
    return placements
