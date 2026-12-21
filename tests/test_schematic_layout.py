"""验证原理图分区框模型、双 EDA 版面检查、多页解析、按区裁图、契约起草与审图报告。"""

import json
import os
import shutil
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from fabloom import project, report
from fabloom.adapters import easyeda
from fabloom.adapters.kicad.author import Drawing
from fabloom.checks import check_schematic_layout, get_design_rules
from fabloom.cli import app
from fabloom.drafting import draft_contracts
from fabloom.modules import Composition

KICAD = pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad"
)
# 最小 1×1 合法 PNG 字节，供离线报告视觉嵌入测试使用。
TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xff\xff"
    b"?\x00\x05\xfe\x02\xfeA\xe2\x1b\x8c\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_drawing_zones_and_dividers(drawing: dict) -> None:
    """校验分区框边界、重叠、位号落框和分隔线约束。

    Args:
        drawing: 基础两点绘图计划。
    """
    valid = dict(
        drawing,
        title_block={
            "title": "Demo",
            "rev": "0.1.0",
            "date": "2026-12-21",
            "company": "Lab",
            "author": "Alice",
            "reviewer": "Bob",
        },
        zones=[
            {
                "name": "left",
                "title": "输入区",
                "subtitle": "3.3V",
                "bounds": [40, 40, 65, 65],
                "refs": ["P1"],
            },
            {
                "name": "right",
                "title": "输出区",
                "bounds": [65, 40, 90, 65],
                "refs": ["P2"],
            },
        ],
        dividers=[{"start": [65, 35], "end": [65, 70]}],
    )
    parsed = Drawing.model_validate(valid)
    assert len(parsed.zones) == 2 and parsed.zones[0].style == "dashed"
    assert parsed.title_block and parsed.title_block.rev == "0.1.0"

    overlap = json.loads(json.dumps(valid))
    overlap["zones"][1]["bounds"] = [60, 40, 90, 65]
    with pytest.raises(ValidationError, match="边界重叠"):
        Drawing.model_validate(overlap)

    outside = json.loads(json.dumps(valid))
    outside["zones"][0]["bounds"] = [10, 10, 30, 30]
    with pytest.raises(ValidationError, match="超出分区"):
        Drawing.model_validate(outside)

    duplicate = json.loads(json.dumps(valid))
    duplicate["zones"][1]["refs"] = ["P1", "P2"]
    with pytest.raises(ValidationError, match="多个分区"):
        Drawing.model_validate(duplicate)

    zero_divider = json.loads(json.dumps(valid))
    zero_divider["dividers"] = [{"start": [65, 35], "end": [65, 35]}]
    with pytest.raises(ValidationError, match="不能重合"):
        Drawing.model_validate(zero_divider)


def test_compose_auto_zones(drawing: dict) -> None:
    """验证模块组合自动生成不重叠虚线分区框并平移分隔线。

    Args:
        drawing: 单个模块基础计划。
    """
    block = json.loads(json.dumps(drawing))
    block["dividers"] = [{"start": [45, 40], "end": [85, 40]}]
    refs = {part["reference"]: part["reference"] for part in block["parts"]}
    nets = {name: name for name in block["nets"]}
    data = {
        "title_block": {"title": "Dual Stage", "rev": "0.1.0", "date": "2026-12-21"},
        "blocks": {"stage": block},
        "instances": [
            {
                "block": "stage",
                "title": "通道一",
                "subtitle": "3.3V 输入",
                "frame": True,
                "padding_mm": 8,
                "refs": refs,
                "nets": nets,
            },
            {
                "block": "stage",
                "title": "通道二",
                "offset": [0, 40],
                "frame": True,
                "padding_mm": 8,
                "refs": {k: f"{k}0" for k in refs},
                "nets": {k: f"{k}_2" for k in nets},
            },
        ],
    }
    expanded = Composition.model_validate(data).expand()
    assert expanded.title_block and expanded.title_block.title == "Dual Stage"
    assert len(expanded.zones) == 2
    assert expanded.zones[0].title == "通道一" and expanded.zones[0].refs == ["P1", "P2"]
    assert expanded.zones[1].bounds[1] == pytest.approx(82.8)
    assert expanded.dividers[1].start == (45.0, 80.0)


def _kicad_sheet_text(
    symbols: list[tuple[str, str, float, float, float]],
    extras: list[str] | None = None,
) -> str:
    """组装供版面规则检查使用的最小 KiCad 原理图文本。

    Args:
        symbols: (位号, 库符号名, x, y, angle) 列表。
        extras: 额外的矩形、折线、文本或子页 S 表达式片段。

    Returns:
        UTF-8 原理图 S 表达式内容。
    """
    rows = []
    for ref, lib_id, x, y, angle in symbols:
        rows.append(
            f'(symbol (lib_id "{lib_id}") (at {x} {y} {angle}) (unit 1) '
            f'(uuid "{uuid4()}") '
            f'(property "Reference" "{ref}" (at {x} {y - 2} 0)) '
            f'(property "Value" "{lib_id.split(":")[-1]}" (at {x} {y + 2} 0)))'
        )
    extra_text = "\n".join(extras or [])
    return (
        f'(kicad_sch (version 20231120) (generator "test") (uuid "{uuid4()}") '
        f'(paper "A4")\n{extra_text}\n' + "\n".join(rows) + ")"
    )


def test_kicad_schematic_layout_rules(tmp_path: Path) -> None:
    """核对 KiCad 原理图无框报错、虚线框通过、重叠、倒置电源、压字和多页解析。

    Args:
        tmp_path: 临时测试产品目录。
    """
    rules = {r["rule_id"] for r in get_design_rules(stage="schematic")["rules"]}
    assert {
        "SCH_ZONING_BOX",
        "SCH_MULTI_SHEET",
        "SCH_TEXT_COLLISION",
        "SCH_POWER_ORIENTATION",
        "SCH_TITLE_BLOCK",
    } <= rules

    root = tmp_path / "sch-check"
    project.initialize(root, "demo")
    sheet, _ = project.sources(root)
    parts = [
        (f"R{i}", "Device:R", 40 + (i % 5) * 12, 40 + (i // 5) * 20, 0.0) for i in range(1, 13)
    ]
    sheet.write_text(_kicad_sheet_text(parts), encoding="utf-8")

    # 12 个实体器件但没有任何分区框、分隔线与标题栏，必须判定 fail。
    missing_zones = check_schematic_layout(root)
    assert missing_zones["status"] == "fail"
    assert any("未检测到分区框或模块分隔线" in item for item in missing_zones["issues"])
    assert any("缺少图框标题栏" in item for item in missing_zones["issues"])

    # 补齐标题栏（与 product.json 版本 0.1.0 对齐）与两个不重叠的虚线分区框后应通过。
    title_block = (
        '(title_block (title "demo") (date "2026-12-21") (rev "v0.1.0 / Rev A") '
        '(company "Lab") (comment 1 "Alice") (comment 2 "Bob"))'
    )
    boxes = [
        title_block,
        "(rectangle (start 30 30) (end 105 70) (stroke (width 0.2) (type dash)))",
        "(rectangle (start 30 75) (end 105 110) (stroke (width 0.2) (type dash)))",
        '(text "电源区" (at 34 34 0))',
        '(text "接口区" (at 34 79 0))',
    ]
    sheet.write_text(_kicad_sheet_text(parts, boxes), encoding="utf-8")
    passed = check_schematic_layout(root)
    assert passed["status"] == "pass", passed
    assert [box["title"] for box in passed["sheets"][0]["boxes"]] == ["电源区", "接口区"]
    assert passed["sheets"][0]["title_block"]["rev"] == "v0.1.0 / Rev A"

    # 注入版本不一致、框重叠、倒置电源符号、拥挤标签以及层次子页。
    child = sheet.with_name("power.kicad_sch")
    child.write_text(
        _kicad_sheet_text([("U1", "Regulator:LDO", 50, 50, 0.0)], [title_block]),
        encoding="utf-8",
    )
    bad_extras = [
        '(title_block (title "demo") (date "2026-12-21") (rev "V1.0") (company "Lab"))',
        "(rectangle (start 30 30) (end 105 75) (stroke (width 0.2) (type dash)))",
        "(rectangle (start 60 50) (end 120 110) (stroke (width 0.2) (type dash)))",
        '(label "SDA" (at 50 50 0))',
        '(label "SCL" (at 50 51 0))',
        '(sheet (at 140 40) (size 20 20) (property "Sheetname" "Power" (at 140 39 0)) '
        '(property "Sheetfile" "power.kicad_sch" (at 140 61 0)))',
    ]
    bad_parts = [*parts, ("#PWR01", "power:GND", 40, 80, 180.0)]
    sheet.write_text(_kicad_sheet_text(bad_parts, bad_extras), encoding="utf-8")
    failed = check_schematic_layout(root)
    assert failed["status"] == "fail"
    assert failed["sheet_count"] == 2
    assert any("与 product.json 版本" in item for item in failed["issues"])
    assert any("重叠分区框" in item for item in failed["issues"])
    assert any("倒置电源或地符号" in item for item in failed["issues"])
    assert any("间距过近" in item for item in failed["manual_review"])


def test_kicad_incomplete_sheets(tmp_path: Path) -> None:
    """缺失子页须列为缺证据，损坏的图纸须给出可定位的诊断。

    Args:
        tmp_path: 隔离的层次图纸目录。
    """
    root = tmp_path / "hierarchy"
    project.initialize(root, "demo")
    sheet, _ = project.sources(root)
    child = sheet.with_name("power.kicad_sch")
    reference = '(sheet (property "Sheet file" "power.kicad_sch"))'
    sheet.write_text(_kicad_sheet_text([], [reference]), encoding="utf-8")
    incomplete = check_schematic_layout(root)
    assert incomplete["status"] == "missing"
    assert child.name in incomplete["missing"][0]
    child.write_text("(kicad_sch", encoding="utf-8")
    result = CliRunner().invoke(app, ["schematic-layout", str(root)])
    assert result.exit_code == 2 and child.name in json.loads(result.stdout)["message"]


@KICAD
def test_kicad_render_zones(product: Path) -> None:
    """验证 KiCad 原理图按已绘制的分区框自动裁出局部高清 PNG。

    Args:
        product: 临时原生 KiCad 工程。
    """
    sheet, _ = project.sources(product)
    runner = CliRunner()
    no_zones = runner.invoke(app, ["render", str(product), "--side", "schematic", "--zones"])
    assert no_zones.exit_code == 2

    raw = sheet.read_text(encoding="utf-8")
    zones = (
        "(rectangle (start 40 38) (end 65 65) (stroke (width 0.2) (type dash)))"
        '(text "左区" (at 42 41 0))'
        "(rectangle (start 66 38) (end 95 65) (stroke (width 0.2) (type dash)))"
        '(text "右区" (at 68 41 0))'
    )
    sheet.write_text(raw[:-1] + zones + ")", encoding="utf-8")
    rendered = runner.invoke(app, ["render", str(product), "--side", "schematic", "--zones"])
    assert rendered.exit_code == 0, rendered.output
    data = json.loads(rendered.stdout)
    assert len(data["zones"]) == 2
    assert all(Path(img).read_bytes().startswith(b"\x89PNG") for img in data["images"])


def test_easyeda_multisheet_and_zoning(tmp_path: Path, qualification: Path) -> None:
    """验证嘉立创多页原理图清单与分区框/分隔线检查。

    Args:
        tmp_path: 临时专业版工程目录。
        qualification: 实测判据目录。
    """
    root = tmp_path / "lceda-multi"
    project.initialize(root, "demo", eda="easyeda")
    hardware = root / "hardware"
    contracts = root / "contracts"
    components = {f"R{i}": f"C{i}" for i in range(1, 13)}
    pins = {f"R{i}.1": "3V3" for i in range(1, 13)}
    page = easyeda.Page(
        project="demo",
        documents=["sheet1", "sheet2"],
        components=components,
        pins=pins,
    )
    (contracts / "easyeda.json").write_text(page.model_dump_json(), encoding="utf-8")
    enet = {
        "version": "2.0.0",
        "components": {
            f"gge{i}": {
                "props": {"Designator": f"R{i}", "Unique ID": f"gge{i}", "Supplier Part": f"C{i}"},
                "pinInfoMap": {"1": {"number": "1", "net": "3V3"}},
            }
            for i in range(1, 13)
        },
    }
    (hardware / "demo.enet").write_text(json.dumps(enet), encoding="utf-8")

    def write_sheet(
        path: Path, uid: str, indices: range, with_boxes: bool, frame_mode: str = "hidden"
    ) -> None:
        rows: list[tuple[str, str, dict]] = [
            ("DOCHEAD", "doc", {"docType": "SCH_PAGE", "uuid": uid}),
            (
                "COMPONENT",
                "frame",
                {"x": 0, "y": 0, "attrs": {"DeviceName": '{"name":"Drawing-Symbol_A4"}'}},
            ),
        ]
        frame_attrs = (
            {
                "Title Block": "1",
                "Name": "Demo Watch",
                "Version": "v0.1.0",
                "@Update Date": "2026-12-21",
                "Company": "Fabloom Lab",
                "Drawed": "Alice",
                "Reviewed": "Bob",
            }
            if frame_mode == "ok"
            else {
                "Title Block": "0",
                "Name": "",
                "@Project Name": "demo",
                "Version": "V1.0",
                "@Update Date": "2026-12-21",
                "Company": "嘉立创EDA",
                "Drawed": "",
                "Reviewed": "",
            }
        )
        for key, value in frame_attrs.items():
            rows.append(("ATTR", f"f_{key}", {"parentId": "frame", "key": key, "value": value}))
        for idx, i in enumerate(indices):
            cid = f"part{i}"
            x = 120 + (idx % 5) * 40
            y = 120 + (idx // 5) * 40
            rows.append(("COMPONENT", cid, {"x": x, "y": y, "rotation": 0}))
            for key, value in (
                ("Designator", f"R{i}"),
                ("Unique ID", f"gge{i}"),
                ("Supplier Part", f"C{i}"),
            ):
                rows.append(("ATTR", f"a{i}_{key}", {"parentId": cid, "key": key, "value": value}))
        if with_boxes:
            rows.extend(
                [
                    (
                        "RECT",
                        "box1",
                        {
                            "dotX1": 80,
                            "dotY1": 80,
                            "dotX2": 220,
                            "dotY2": 220,
                            "strokeStyle": "dash",
                        },
                    ),
                    (
                        "RECT",
                        "box2",
                        {
                            "dotX1": 230,
                            "dotY1": 80,
                            "dotX2": 360,
                            "dotY2": 220,
                            "strokeStyle": "dash",
                        },
                    ),
                    ("TEXT", "t1", {"x": 90, "y": 210, "value": "区一"}),
                    ("TEXT", "t2", {"x": 240, "y": 210, "value": "区二"}),
                ]
            )
        content = "\n".join(
            json.dumps({"type": kind, "id": key}) + "||" + json.dumps(row) + "|"
            for kind, key, row in rows
        )
        path.write_text(content, encoding="utf-8")

    write_sheet(
        hardware / "P1.esch2", "sheet1", range(1, 11), with_boxes=False, frame_mode="hidden"
    )
    write_sheet(hardware / "P2.esch2", "sheet2", range(11, 13), with_boxes=False, frame_mode="ok")
    check = easyeda.easyeda_check(contracts / "easyeda.json", hardware / "demo.enet", hardware)
    assert check["status"] == "manual_review" and check["components"] == 12

    layout_fail = check_schematic_layout(root)
    assert layout_fail["status"] == "fail" and layout_fail["sheet_count"] == 2
    assert any("未检测到分区框或模块分隔线" in item for item in layout_fail["issues"])
    assert any("关闭了图框标题栏" in item for item in layout_fail["issues"])
    assert any("与 product.json 版本" in item for item in layout_fail["issues"])
    assert any("模板默认值" in item for item in layout_fail["manual_review"])

    # 即使还缺少制造和实测资料，版面违规也应优先使验收和报告失败。
    shutil.copyfile(qualification / "qualification.json", root / "qualification.json")
    runner = CliRunner()
    assessment = runner.invoke(app, ["assess", str(root)])
    assert assessment.exit_code == 1, assessment.stdout
    failed = json.loads(assessment.stdout)
    assert failed["checks"]["schematic_layout"] == layout_fail
    output = tmp_path / "zoning.html"
    with patch("fabloom.acceptance.check_schematic_layout", wraps=check_schematic_layout) as layout:
        generated = runner.invoke(app, ["report", str(root), str(output)])
    assert generated.exit_code == 1, generated.stdout
    assert layout.call_count == 1
    html = output.read_text(encoding="utf-8")
    payload = json.loads(html.split('id="data">', 1)[1].split("</script>", 1)[0])
    assert "schematic_layout" not in payload
    assert payload["assessment"] == failed
    assert json.loads(generated.stdout)["status"] == failed["status"] == "fail"

    write_sheet(hardware / "P1.esch2", "sheet1", range(1, 11), with_boxes=True, frame_mode="ok")
    layout_pass = check_schematic_layout(root)
    assert layout_pass["status"] == "pass", layout_pass
    assert [box["title"] for box in layout_pass["sheets"][0]["boxes"]] == ["区一", "区二"]
    corrected = runner.invoke(app, ["assess", str(root)])
    assert corrected.exit_code == 2
    assert json.loads(corrected.stdout)["checks"]["schematic_layout"] == layout_pass


def test_missing_schematic_evidence(tmp_path: Path, qualification: Path) -> None:
    """缺少原理图时，验收摘要和报告均须标明缺失原因。

    Args:
        tmp_path: 空白工程与报告目录。
        qualification: 实测判据目录。
    """
    root = tmp_path / "empty"
    project.initialize(root)
    shutil.copyfile(qualification / "qualification.json", root / "qualification.json")
    result = CliRunner().invoke(app, ["assess", str(root)])
    assert result.exit_code == 2
    assessment = json.loads(result.stdout)
    layout = assessment["checks"]["schematic_layout"]
    assert layout["status"] == assessment["status"] == "missing"
    assert layout["reason"] in assessment["missing"]
    summary = report.review_report(root, tmp_path / "empty.html")
    assert summary["status"] == "missing" and summary["missing"] == assessment["missing"]


def test_draft_contracts_and_report_visuals(tmp_path: Path) -> None:
    """验证从原生工程起草契约骨架与离线报告内嵌审图预览及 EasyEDA 装配兼容。

    Args:
        tmp_path: 临时产品目录。
    """
    root = tmp_path / "draft-demo"
    project.initialize(root, "demo", eda="easyeda")
    (root / "audit").mkdir(exist_ok=True)
    (root / "audit/schematic.png").write_bytes(TINY_PNG)
    (root / "sourcing.json").write_text(
        json.dumps(
            {
                "captured": "2026-01-01T00:00:00Z",
                "currency": "CNY",
                "assumptions": "测试",
                "offers": {
                    "C1": {
                        "manufacturer": "TI",
                        "mpn": "BQ24074",
                        "refs": ["U1"],
                        "library": "basic",
                        "stock": 100,
                        "tiers": {"1": "5.00"},
                        "verified": True,
                        "source": "测试",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    fake_design = {
        "product": "demo",
        "files": {},
        "schematic": {
            "components": {
                "U1": {"mpn": "BQ24074", "lcsc": "C1", "value": "BQ24074", "footprint": "QFN-16"},
                "J1": {"mpn": "USB-C", "lcsc": "C2", "value": "USB-C", "footprint": "USB-C"},
            },
            "nets": {"VBUS": ["J1.1", "U1.13"], "GND": ["J1.2", "U1.17"]},
        },
        "board": {
            "mechanical": {"width_mm": 40.0, "height_mm": 30.0, "round_drills": []},
            "footprints": {
                "U1": {"layer": 2, "angle": 90, "origin_mm": [10.0, 20.0], "board_mm": [5.0, 6.0]}
            },
            "pad_centers_mm": {"U1.1": [[11.0, 18.0]]},
        },
    }
    with patch("fabloom.drafting.inspect_design", return_value=fake_design):
        draft_dir = tmp_path / "drafts"
        result = draft_contracts(root, draft_dir)
    assert result["status"] == "manual_review"
    assert result["counts"]["suggested_zones"] == 2
    assert (draft_dir / "schematic-zones.json").is_file()
    assert (draft_dir / "pinmap.json").is_file()
    assert (draft_dir / "mechanical.json").is_file()

    assessment = {
        "status": "manual_review",
        "revision": "rev1234567890abcd",
        "missing": [],
        "checks": {"production": {"status": "pass"}},
        "criteria": {},
        "trials": {},
        "stale": [],
    }
    html_out = tmp_path / "review.html"
    with (
        patch.object(report, "assessment_details", return_value=(assessment, fake_design)),
        patch.object(report, "design_revision", return_value=assessment["revision"]),
    ):
        summary = report.review_report(root, html_out)
    assert summary["assembly_count"] == 1 and summary["visual_count"] == 1
    html_text = html_out.read_text(encoding="utf-8")
    assert "data:image/png;base64," in html_text
    assert '"side": "B.Cu"' in html_text
    assert "[6.0, 8.0]" in html_text


def test_architecture_guards_and_easyeda_crystal_layout(tmp_path: Path) -> None:
    """验证分层架构无跨适配器反向依赖、CLI 分组面板及 EasyEDA 晶振过孔对称检查。

    Args:
        tmp_path: 临时专业版测试工程目录。
    """
    import ast

    from fabloom.checks import check_layout

    src_root = Path(__file__).resolve().parents[1] / "src/fabloom"
    # 1. core.py 不得依赖 adapters，且非 KiCad 专用模块不得再反向依赖 adapters.kicad.author。
    core_text = (src_root / "core.py").read_text(encoding="utf-8")
    assert "adapters" not in core_text
    easyeda_text = (src_root / "adapters/easyeda.py").read_text(encoding="utf-8")
    assert ".kicad" not in easyeda_text
    for py in src_root.glob("*.py"):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and "kicad.author" in node.module:
                assert py.name == "modules.py", f"{py.name} 不应直接依赖 adapters.kicad.author"

    # 2. CLI 帮助按阶段分组显示，旧兼容命令 install-skills 隐藏但仍可调用。
    runner = CliRunner()
    help_out = runner.invoke(app, ["--help"])
    assert help_out.exit_code == 0
    for panel in ("工作区与客户端", "工程与原理图", "手册与选型", "PCB 与仿真", "制造与验收"):
        assert panel in help_out.stdout
    assert "install-skills" not in help_out.stdout

    # 3. EasyEDA 工程的 check_layout 与 KiCad 对称检查晶振禁过孔。
    root = tmp_path / "lceda-crystal"
    project.initialize(root, "demo", eda="easyeda")
    (root / "contracts/pinmap.json").write_text(
        json.dumps(
            {"pins": [{"pin": "Y1.1", "net": "XTAL", "voltage_v": 3.3, "role": "crystal_clock"}]}
        ),
        encoding="utf-8",
    )
    fake_design = {
        "product": "demo",
        "files": {"hardware/demo.enet": "abc"},
        "schematic": {"components": {"Y1": {}}, "nets": {"XTAL": ["Y1.1"]}},
        "board": {
            "pads": {"Y1.1": "XTAL"},
            "pad_centers_mm": {"Y1.1": [[1.0, 1.0]]},
            "via_count": {"XTAL": 1},
            "footprints": {},
        },
    }
    with (
        patch("fabloom.checks.inspect_design", return_value=fake_design),
        patch("fabloom.checks.easyeda_report", return_value={"status": "pass"}),
    ):
        layout = check_layout(root)
    assert layout["status"] == "fail"
    assert layout["crystal"] == [{"net": "XTAL", "via_count": 1, "status": "fail"}]
