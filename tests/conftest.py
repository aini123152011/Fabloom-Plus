"""按测试需要构造隔离输入，避免依赖本机工程、器件库和厂商数据。"""

import json
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from fabloom import project


@pytest.fixture
def drawing() -> dict:
    """构造两个单脚无源器件的最小接线计划。

    Returns:
        包含局部网络、引脚与物料属性的独立计划。
    """
    return {
        "parts": [
            {
                "reference": f"P{index}",
                "symbol": "Test:Pin",
                "value": "Pin",
                "at": [x, 50.8],
                "footprint": "Test:Pin",
                "properties": {
                    "Manufacturer": "Fixture",
                    "MPN": f"Pin{index}",
                    "LCSC": f"C{index}",
                },
            }
            for index, x in enumerate([50.8, 76.2], 1)
        ],
        "wires": [["P1.1", "P2.1"]],
        "labels": {"LINK": [50.8, 50.8]},
        "nets": {"/LINK": ["P1.1", "P2.1"]},
    }


@pytest.fixture
def product(tmp_path: Path, drawing: dict) -> Path:
    """在带空格的中文路径写入可供官方 CLI 回读的最小原生输入。

    Args:
        tmp_path: pytest 管理的临时目录。
        drawing: 两个端点的计划，位置单位为毫米。

    Returns:
        含单条连接、机械尺寸和独立报价的产品目录。
    """
    root = tmp_path / "硬件 验证"
    project.initialize(root, "test")
    sheet, board = project.sources(root)
    project.write_json(sheet.with_suffix(".kicad_pro"), {})
    project.write_json(root / "drawing.json", drawing)
    project.write_json(root / "contracts/mechanical.json", {"width_mm": 20, "height_mm": 10})
    project.write_json(
        root / "contracts/pinmap.json",
        {
            "pins": [
                {"pin": pin, "net": "/LINK", "voltage_v": 3.3} for pin in drawing["nets"]["/LINK"]
            ]
        },
    )
    sheet_id = uuid4()
    symbols = []
    footprints = []
    offers = {}
    for index, part in enumerate(drawing["parts"], 1):
        ref = part["reference"]
        uid = uuid4()
        fields = {
            "Reference": ref,
            "Value": part["value"],
            "Footprint": part["footprint"],
            **part["properties"],
        }
        properties = " ".join(
            f'(property "{key}" "{value}" (at 0 0 0))' for key, value in fields.items()
        )
        symbols.append(f'''(symbol (lib_id "Test:Pin") (at {part["at"][0]} 50.8 0) (unit 1)
            (in_bom yes) (on_board yes) (uuid "{uid}") {properties}
            (instances (project "test" (path "/{sheet_id}" (reference "{ref}") (unit 1)))))''')
        attributes = " ".join(
            f'(property "{name}" "{value}" (at 0 0) (layer "F.Fab") hide)'
            for name, value in part["properties"].items()
        )
        footprints.append(f'''(footprint "Test:Pin" (layer "F.Cu") (at {94 + 10 * index} 75)
            (property "Reference" "{ref}" (at 0 -2) (layer "F.SilkS"))
            (property "Value" "Pin" (at 0 2) (layer "F.Fab"))
            {attributes} (path "/{uid}") (attr through_hole)
            (pad "1" thru_hole circle (at 0 0) (size 1.6 1.6) (drill 0.8)
                (layers "*.Cu" "*.Mask") (net 1 "/LINK") (pinfunction "IO") (pintype "passive")))''')
        offers[fields["LCSC"]] = {
            "manufacturer": fields["Manufacturer"],
            "mpn": fields["MPN"],
            "refs": [ref],
            "library": "basic",
            "stock": 1000,
            "tiers": {"1": "0.10"},
            "verified": True,
            "source": "测试报价",
        }
    project.write_json(
        root / "sourcing.json",
        {
            "captured": "2026-01-01T00:00:00Z",
            "currency": "USD",
            "assumptions": "测试用",
            "offers": offers,
        },
    )
    sheet.write_text(
        f'''(kicad_sch (version 20231120) (generator "test") (uuid "{sheet_id}")
        (lib_symbols (symbol "Test:Pin" (in_bom yes) (on_board yes)
            (property "Reference" "P" (at 0 0 0)) (property "Value" "Pin" (at 0 0 0))
            (symbol "Pin_1_1" (pin passive line (at 0 0 90) (length 2.54) (name "IO") (number "1")))))
        (wire (pts (xy 50.8 50.8) (xy 76.2 50.8)) (stroke (width 0) (type default)))
        (label "LINK" (at 50.8 50.8 0))
        {" ".join(symbols)} (sheet_instances (path "/" (page "1"))))''',
        encoding="utf8",
    )
    board.write_text(
        f"""(kicad_pcb (version 20240108) (generator "test")
        (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (34 "B.Paste" user) (35 "F.Paste" user)
            (36 "B.SilkS" user) (37 "F.SilkS" user) (38 "B.Mask" user) (39 "F.Mask" user)
            (44 "Edge.Cuts" user) (49 "F.Fab" user))
        (net 1 "/LINK") {" ".join(footprints)}
        (gr_rect (start 100 70) (end 120 80) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))
        (segment (start 104 75) (end 114 75) (width 0.2) (layer "F.Cu") (net 1)))""",
        encoding="utf8",
    )
    return root


@pytest.fixture
def qualification(tmp_path: Path) -> Path:
    """创建可独立追踪的两路电流和通断判据。

    Args:
        tmp_path: 临时工作区。

    Returns:
        含验收计划的目录。
    """
    root = tmp_path / "product"
    root.mkdir()
    checks = {
        name: dict(description=name, unit="bool", minimum=1, maximum=1)
        for name in ("assembled", "off")
    }
    checks.update(
        {name: dict(description=name, unit="mA", minimum=1, maximum=2) for name in ("a_ma", "b_ma")}
    )
    project.write_json(root / "qualification.json", {"checks": checks})
    return root


@pytest.fixture
def options(product: Path) -> dict:
    """为每个端点配置独立替代报价。

    Args:
        product: 包含两种物料的临时工程。

    Returns:
        同一采集时间的候选清单，价格单位为美元。
    """
    catalog = json.loads((product / "sourcing.json").read_bytes())
    candidates = {}
    for code, offer in catalog["offers"].items():
        candidates[code + "0"] = {
            "replaces": code,
            "offer": dict(offer, refs=[], mpn=offer["mpn"] + "A", tiers={"1": "0.06"}),
            "footprint": "Test:Pin",
            "pinout": "引脚相同",
            "electrical": "额定值已核对",
        }
    return {
        "captured": catalog["captured"],
        "currency": catalog["currency"],
        "candidates": candidates,
    }


@pytest.fixture
def manual() -> bytes:
    """创建可检索的单页引脚定义和电气参数表。

    Returns:
        含版本、表头及测试保证值的 PDF 字节。
    """
    pdf = PdfWriter()
    page = pdf.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"""BT /F1 12 Tf 30 750 Td 18 TL
        (Revision 1) Tj T*
        (Pin Name Function) Tj T*
        (1 IO bidirectional) Tj T*
        (Recommended Operating Conditions) Tj T*
        (Symbol Parameter Min Typ Max Unit) Tj T*
        (VDD Supply voltage 2.5 3.3 3.6 V) Tj ET""")
    page.replace_contents(stream)
    output = BytesIO()
    pdf.write(output)
    return output.getvalue()


@pytest.fixture
def tiny_png() -> bytes:
    """提供离线报告的测试图。

    Returns:
        单个白色像素的 PNG 文件内容。
    """
    return (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xff\xff"
        b"?\x00\x05\xfe\x02\xfeA\xe2\x1b\x8c\x00\x00\x00\x00IEND\xaeB`\x82"
    )
