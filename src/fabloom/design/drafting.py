"""从已保存的原生设计自动推导待核对的契约骨架与原理图分区建议。"""

import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..core.storage import write_json
from ..project import inspect_design, product_at

_VOLTAGE_PATTERN = re.compile(r"(?:^|[^0-9])(\d+)V(\d)?(?:$|[^0-9])", re.IGNORECASE)
_POWER_KEYWORDS = (
    "VCC",
    "VDD",
    "VBUS",
    "VBAT",
    "VSYS",
    "SYS",
    "3V3",
    "5V",
    "1V8",
    "1V2",
    "LDO",
    "PWR",
)
_GND_KEYWORDS = ("GND", "VSS", "PGND", "AGND", "DGND")
_CRYSTAL_KEYWORDS = ("XTAL", "OSC", "CLK", "HSE", "LSE")


def _infer_voltage(net: str) -> float:
    """根据网络名推断标称电压，无法识别时回退为 3.3 V 待复核。

    Args:
        net: 原理图导出的网络名。

    Returns:
        估算电压，单位为伏。
    """
    upper = net.upper()
    if any(token in upper for token in _GND_KEYWORDS):
        return 0.0
    if "VBUS" in upper or "USB_5V" in upper or upper == "5V":
        return 5.0
    if "VBAT" in upper or upper == "BAT":
        return 4.2
    if "SYS" in upper:
        return 4.4
    match = _VOLTAGE_PATTERN.search(upper)
    if match:
        whole = int(match.group(1))
        frac = int(match.group(2)) if match.group(2) else 0
        if 0 <= whole <= 48:
            return round(whole + frac / 10.0, 2)
    return 3.3


def _classify_zone(ref: str, comp: dict[str, Any], nets: set[str]) -> str:
    """按位号、型号描述和连接网络把实体器件归类到建议的原理图功能分区。

    Args:
        ref: 器件位号。
        comp: 原生回读的器件属性。
        nets: 该器件连接的全部网络名集合。

    Returns:
        建议的中文功能分区名称。
    """
    prefix = re.match(r"^[A-Za-z]+", ref)
    head = prefix.group(0).upper() if prefix else ""
    text = f"{comp.get('value') or ''} {comp.get('mpn') or ''} {comp.get('symbol') or ''}".upper()
    net_blob = " ".join(nets).upper()
    if head in {"J", "P", "CN", "CON", "USB"}:
        return "对外接口与接插件"
    if head in {"SW", "K", "KEY", "BTN"}:
        return "按键与人机交互"
    if head in {"Y", "X"} or any(tok in text for tok in ("XTAL", "CRYSTAL", "OSC")):
        return "时钟与主控核心"
    if any(
        tok in text
        for tok in (
            "BQ24",
            "TP40",
            "LDO",
            "AP21",
            "AMS11",
            "BUCK",
            "BOOST",
            "DCDC",
            "MAX17",
            "SY8",
            "MP15",
            "TPS6",
            "REG",
        )
    ):
        return "电源路径与稳压"
    if any(
        tok in text for tok in ("ESP32", "STM32", "NRF5", "RP2040", "GD32", "CH32", "ATMEGA", "MCU")
    ):
        return "时钟与主控核心"
    if any(
        tok in text
        for tok in (
            "LIS2",
            "BMI",
            "MPU",
            "MAX30",
            "SHT",
            "BMP",
            "BME",
            "AHT",
            "INMP",
            "MAX98",
            "CST81",
            "ST77",
            "PCA9",
            "SENS",
        )
    ):
        return "传感、显示与外设"
    if head == "U":
        return "核心芯片与功能 IC"
    if head in {"Q", "M"} or any(tok in text for tok in ("MOS", "ESD", "TVS")):
        return "功率驱动与保护"
    if head in {"R", "C", "L", "FB", "D", "LED"}:
        if nets and all(
            any(tok in net.upper() for tok in (*_POWER_KEYWORDS, *_GND_KEYWORDS)) for net in nets
        ):
            return "电源去耦与滤波"
        if any(
            tok in net_blob
            for tok in ("SDA", "SCL", "SPI", "MOSI", "MISO", "SCK", "TX", "RX", "I2S", "BCLK")
        ):
            return "传感、显示与外设"
    return "外围阻容与辅助电路"


def _suggest_zones(
    components: dict[str, dict[str, Any]], nets: dict[str, list[str]]
) -> list[dict[str, Any]]:
    """根据器件角色与连接关系生成原理图虚线分区与网格排布建议。

    Args:
        components: 位号到器件属性的映射。
        nets: 网名到端点列表的映射。

    Returns:
        含分区标题、归属位号列表及建议网格位置的列表。
    """
    ref_nets: dict[str, set[str]] = defaultdict(set)
    for net_name, endpoints in nets.items():
        for pin in endpoints:
            ref_nets[pin.partition(".")[0]].add(net_name)
    grouped: dict[str, list[str]] = defaultdict(list)
    for ref in sorted(components):
        if ref.startswith("#"):
            continue
        zone = _classify_zone(ref, components[ref], ref_nets.get(ref, set()))
        grouped[zone].append(ref)
    order = (
        "电源路径与稳压",
        "电源去耦与滤波",
        "时钟与主控核心",
        "传感、显示与外设",
        "功率驱动与保护",
        "对外接口与接插件",
        "按键与人机交互",
        "核心芯片与功能 IC",
        "外围阻容与辅助电路",
    )
    ordered_names = [name for name in order if name in grouped] + [
        name for name in sorted(grouped) if name not in order
    ]
    suggestions: list[dict[str, Any]] = []
    cols = 3 if len(ordered_names) >= 5 else 2
    for idx, title in enumerate(ordered_names):
        refs = grouped[title]
        row, col = divmod(idx, cols)
        suggestions.append(
            {
                "zone_index": idx + 1,
                "title": title,
                "grid": {"row": row + 1, "col": col + 1},
                "count": len(refs),
                "refs": refs,
                "style": "dashed",
            }
        )
    return suggestions


def draft_contracts(project: Path, output: Path | None = None) -> dict[str, Any]:
    """从原生原理图与 PCB 回读自动生成待人工复核的契约骨架及原理图分区建议。

    Args:
        project: 产品根目录。
        output: 可选的新目录路径，传入时将草案 JSON 独占写入该目录，不覆盖已有契约。

    Returns:
        pinmap、sourcing、mechanical 草案以及原理图推荐分区方案，状态始终为 manual_review。

    Raises:
        FileExistsError: 指定的 output 目录已存在。
    """
    product = product_at(project)
    design = inspect_design(project)
    sheet = design.get("schematic")
    board = design.get("board")
    if not sheet and not board:
        return {"status": "missing", "reason": "缺少已保存的原生原理图或 PCB，无法起草契约。"}

    pinmap_pins: list[dict[str, Any]] = []
    sourcing_offers: dict[str, dict[str, Any]] = {}
    zone_suggestions: list[dict[str, Any]] = []
    if sheet:
        components: dict[str, dict[str, Any]] = sheet.get("components", {})
        nets: dict[str, list[str]] = sheet.get("nets", {})
        zone_suggestions = _suggest_zones(components, nets)
        # 提取主控 IC 与接口引脚作为 pinmap 起点，忽略电源地网和普通无源阻容。
        for net_name in sorted(nets):
            upper = net_name.upper()
            is_ground = any(tok in upper for tok in _GND_KEYWORDS)
            if is_ground or net_name.startswith("unconnected-("):
                continue
            role = (
                "crystal_clock"
                if any(tok in upper for tok in _CRYSTAL_KEYWORDS)
                else ("power" if any(tok in upper for tok in _POWER_KEYWORDS) else "signal")
            )
            voltage = _infer_voltage(net_name)
            for endpoint in sorted(nets[net_name]):
                ref = endpoint.partition(".")[0]
                if not re.match(r"^(U|J|P|CN|SW)\d+", ref, re.IGNORECASE):
                    continue
                pinmap_pins.append(
                    {
                        "pin": endpoint,
                        "net": net_name,
                        "voltage_v": voltage,
                        "role": role,
                    }
                )
        grouped_parts: dict[str, dict[str, Any]] = {}
        for ref, comp in sorted(components.items()):
            if ref.startswith("#"):
                continue
            code = str(comp.get("lcsc") or comp.get("mpn") or f"TODO_{ref}")
            entry = grouped_parts.setdefault(
                code,
                {
                    "manufacturer": comp.get("manufacturer") or "TODO",
                    "mpn": comp.get("mpn") or comp.get("value") or "TODO",
                    "refs": [],
                    "library": "other",
                    "stock": None,
                    "tiers": {},
                    "verified": False,
                    "source": "自动从原生原理图提取，需核对库存与阶梯价",
                },
            )
            entry["refs"].append(ref)
        sourcing_offers = grouped_parts

    mechanical_draft: dict[str, Any] | None = None
    if board and isinstance(board.get("mechanical"), dict):
        mech = board["mechanical"]
        if mech.get("width_mm") and mech.get("height_mm"):
            mechanical_draft = {
                "width_mm": mech["width_mm"],
                "height_mm": mech["height_mm"],
                "holes": mech.get("round_drills", []),
                "anchors": {},
            }

    drafts: dict[str, Any] = {
        "pinmap.json": {"pins": pinmap_pins},
        "sourcing.json": {
            "captured": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "currency": "CNY",
            "assumptions": "由 draft-contracts 自动生成，请补全供应商报价与库存后核验。",
            "offers": sourcing_offers,
        },
        "schematic-zones.json": {
            "product": product.name,
            "eda": product.eda,
            "recommended_multi_sheet": len(sheet.get("components", {})) > 45 if sheet else False,
            "zones": zone_suggestions,
        },
    }
    if mechanical_draft is not None:
        drafts["mechanical.json"] = mechanical_draft

    written: list[str] = []
    if output is not None:
        target = output.resolve()
        if target.exists():
            raise FileExistsError(f"草案输出目录已存在 {target}")
        target.mkdir(parents=True, exist_ok=False)
        for filename, content in drafts.items():
            dest = target / filename
            write_json(dest, content)
            written.append(str(dest))

    return {
        "status": "manual_review",
        "product": product.name,
        "eda": product.eda,
        "counts": {
            "pinmap_pins": len(pinmap_pins),
            "sourcing_offers": len(sourcing_offers),
            "suggested_zones": len(zone_suggestions),
            "has_mechanical": mechanical_draft is not None,
        },
        "written": written,
        "drafts": drafts,
        "manual_review": [
            "草案仅供参考，请逐项核对电平、GPIO 复用、物料实时价格及库存后再合并到正式契约。",
            "原理图分区建议可直接用于绘制虚线分区框或拆分多页原理图。",
        ],
    }
