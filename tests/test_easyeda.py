"""专业版网表完整性及板图同号焊盘回归。"""

import json
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

from fabloom.adapters import easyeda
from fabloom.design.easyeda_revision import revise_easyeda
from fabloom.manufacturing import check_easyeda_files
from fabloom.workspace import integration


def test_duplicate_pads() -> None:
    """覆盖散热焊盘同号、引脚悬空、身份错误和部分读取。"""
    page = easyeda.Page(
        project="demo",
        document="sheet",
        board="board",
        components={"U2": "C1"},
        pins={"U2.19": "GND", "U2.5": None},
    )
    identity = {"designator": "U2", "supplierId": "C1", "uniqueId": "gge19"}
    sheet = {
        "components": [
            {
                **identity,
                "componentType": "part",
                "pins": [{"number": "19", "net": "GND"}, {"number": "5", "net": ""}],
            }
        ],
        "netlistAvailable": True,
    }
    pads = [
        {"padNumber": "19", "net": "GND"},
        {"padNumber": "19", "net": "GND"},
        {"padNumber": "5", "net": ""},
    ]
    board = {"components": [{**identity, "pads": pads}]}
    assert easyeda.compare_page(page, sheet)["status"] == "pass"
    report = easyeda.compare_board(page, sheet, board)
    assert report["status"] == "pass" and report["pads"] == 3 and report["pins"] == 2
    pads[0]["net"] = "+3V3"
    assert "U2.19" in easyeda.compare_board(page, sheet, board)["issues"][0]
    pads[0]["net"] = "GND"
    board["components"][0]["uniqueId"] = "other"
    assert easyeda.compare_board(page, sheet, board)["status"] == "fail"
    assert easyeda.compare_board(page, sheet, {**board, "partial": True})["status"] == "missing"


def test_testpoint_without_order_code() -> None:
    """测试焊盘允许空料号，但仍须在原理图和 PCB 中逐一匹配。"""
    page = easyeda.Page(
        project="demo",
        document="sheet",
        board="board",
        components={"TP1": None},
        pins={"TP1.1": "TX"},
    )
    identity = {"designator": "TP1", "supplierId": "", "uniqueId": "probe"}
    part = {**identity, "componentType": "part", "pins": [{"number": "1", "net": "TX"}]}
    sheet = {"components": [part], "netlistAvailable": True}
    footprint = {**identity, "pads": [{"padNumber": "1", "net": "TX"}]}
    board = {"components": [footprint]}
    assert easyeda.compare_page(page, sheet)["status"] == "pass"
    assert easyeda.compare_board(page, sheet, board)["status"] == "pass"
    assert easyeda.compare_board(page, sheet, {"components": []})["status"] == "fail"
    assert easyeda.compare_page(page, {**sheet, "components": []})["status"] == "fail"
    footprint["supplierId"] = "C1"
    assert easyeda.compare_board(page, sheet, board)["status"] == "fail"


def test_profiles(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证工作台可独立使用，区分缺少官方程序与编辑器未连接。

    Args:
        monkeypatch: 隔离本机官方工具及运行结果。
    """
    monkeypatch.setattr(integration.shutil, "which", lambda name: None)
    assert integration.doctor()["status"] == "pass"
    for profile, site in [("kicad", "kicad.org"), ("easyeda", "pro.lceda.cn")]:
        result = integration.doctor(profile)
        assert result["status"] == "missing" and site in result["reason"]
    monkeypatch.setattr(
        integration.shutil, "which", lambda name: name if name == "lceda-pro" else None
    )
    response = subprocess.CompletedProcess([], 0, b'{"ok":true,"value":{"connected":false}}')
    monkeypatch.setattr(integration.subprocess, "run", lambda *args, **kwargs: response)
    result = integration.doctor("easyeda")
    assert result["status"] == "pass" and result["connected"] is False
    response.stdout = b'{"ok":false}'
    assert integration.doctor("easyeda")["status"] == "missing"


def test_netlist(tmp_path: Path) -> None:
    """检查 ENET 工程绑定、引脚变更和离线检查状态。

    Args:
        tmp_path: 隔离的制造网表目录。
    """
    page = easyeda.Page(
        project="demo",
        project_uuid="copy",
        document="page",
        components={"U1": "C1"},
        pins={"U1.1": "GND"},
    )
    manifest = tmp_path / "page.json"
    manifest.write_text(page.model_dump_json(), encoding="utf8")
    path = tmp_path / "sheet.enet"
    part = {
        "props": {"Designator": "U1", "Unique ID": "gge1", "Supplier Part": "C1"},
        "pinInfoMap": {"1": {"number": "1", "net": "GND"}},
    }
    data = {"version": "2.0.0", "projectId": "copy", "components": {"gge1": part}}
    path.write_text(json.dumps(data), encoding="utf8")
    assert easyeda.easyeda_check(manifest)["status"] == "missing"
    assert easyeda.easyeda_check(manifest, path)["status"] == "manual_review"
    part["pinInfoMap"]["1"]["net"] = "VCC"
    path.write_text(json.dumps(data), encoding="utf8")
    assert easyeda.easyeda_check(manifest, path)["status"] == "fail"
    data["projectId"] = "original"
    path.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="工程编号"):
        easyeda.easyeda_check(manifest, path)


def test_saved_archive(tmp_path: Path) -> None:
    """核对专业版文档绑定、同号焊盘、改版文字与过孔。

    Args:
        tmp_path: 临时归档与证据目录。
    """
    page = tmp_path / "page.json"
    page.write_text(
        easyeda.Page(
            project="test",
            document="sch",
            board="pcb",
            components={"P1": "C1"},
            pins={"P1.1": "GND"},
        ).model_dump_json(),
        encoding="utf8",
    )
    baseline = tmp_path / "source.epro2"
    candidate = tmp_path / "candidate.epro2"
    plan = tmp_path / "revision.json"
    output = tmp_path / "review"
    move = {"text": "ID", "before": [1, 2], "after": [3, 4]}
    via = {"net": "GND", "x": 50, "y": 25, "hole_diameter": 12, "diameter": 24}
    spec = {"project": "test", "silk": {"label": move}, "schematic": {"note": move}, "vias": [via]}
    plan.write_text(json.dumps(spec), encoding="utf8")
    for archive, x, y in [(baseline, 1, 2), (candidate, 3, 4)]:
        rows = []
        for kind, uid in [("SCH_PAGE", "sch"), ("PCB", "pcb")]:
            rows.append(("DOCHEAD", uid, {"docType": kind, "uuid": uid}))
            rows.append(("COMPONENT", "part", {"attrs": {"Unique ID": "instance"}}))
            for key, value in (("Designator", "P1"), ("Supplier Part", "C1")):
                rows.append(("ATTR", key, {"parentId": "part", "key": key, "value": value}))
            if kind == "SCH_PAGE":
                rows.append(("TEXT", "note", {"value": "ID", "x": x, "y": -y}))
            else:
                rows.append(("STRING", "label", {"text": "ID", "x": x, "y": y}))
                for pad in ("a", "b"):
                    rows.append(
                        ("PAD_NET", json.dumps(["PAD_NET", "part", "1", pad]), {"padNet": "GND"})
                    )
        if archive == candidate:
            rows.append(
                (
                    "VIA",
                    "via",
                    {
                        "centerX": 50,
                        "centerY": 25,
                        "netName": "GND",
                        "holeDiameter": 12,
                        "viaDiameter": 24,
                        "locked": False,
                    },
                )
            )
        with ZipFile(archive, "x") as bundle:
            bundle.writestr("project2.json", '{"title":"test"}')
            bundle.writestr(
                "data.epru",
                "\n".join(
                    json.dumps({"type": kind, "id": uid}) + "||" + json.dumps(row) + "|"
                    for kind, uid, row in rows
                ),
            )
    with pytest.raises(ValueError):
        revise_easyeda(page, baseline, plan, output, baseline)
    assert not output.exists()
    report = revise_easyeda(page, baseline, plan, output, candidate)
    assert (
        report["status"] == "manual_review"
        and report["added_vias"] == 1
        and report["moved_texts"] == 2
    )
    observed = json.loads((output / "candidate-checks.json").read_bytes())
    assert observed["board"]["pads"] == 2 and observed["board"]["pins"] == 1
    assert observed["drc"]["status"] == "missing"
    extra = tmp_path / "unplanned.epro2"
    with ZipFile(candidate) as source, ZipFile(extra, "x") as altered:
        altered.writestr("project2.json", source.read("project2.json"))
        altered.writestr(
            "data.epru",
            source.read("data.epru")
            + b'\n{"type":"ATTR","id":"new"}||{"parentId":"part","key":"Footprint","value":"other"}|',
        )
    with pytest.raises(ValueError, match="PCB.ATTR"):
        revise_easyeda(page, baseline, plan, tmp_path / "unused", extra)
    assert not (tmp_path / "unused").exists()


def test_native_project_and_evidence(tmp_path: Path) -> None:
    """验证专业版直接保存的图页、背面同号焊盘与原生检查的失效条件。

    Args:
        tmp_path: 临时产品目录。
    """
    from fabloom.project import fingerprints
    from fabloom.verification import easyeda_report

    hardware = tmp_path / "hardware"
    hardware.mkdir()
    contracts = tmp_path / "contracts"
    contracts.mkdir()
    audit = tmp_path / "audit"
    audit.mkdir()
    page = easyeda.Page(
        project="demo",
        document="sheet",
        board="board",
        components={"U1": "C1"},
        pins={"U1.1": "GND"},
    )
    manifest = contracts / "easyeda.json"
    manifest.write_text(page.model_dump_json(), encoding="utf8")
    props = {"Designator": "U1", "Unique ID": "gge1", "Supplier Part": "C1", "Footprint": "foot"}
    netlist = hardware / "demo.enet"
    component = {"props": props, "pinInfoMap": {"1": {"number": "1", "net": "GND"}}}
    netlist.write_text(json.dumps({"version": "2.0.0", "components": {"gge1": component}}))
    for kind, uid, name in [("SCH_PAGE", "sheet", "P1.esch2"), ("PCB", "board", "PCB1.epcb2")]:
        rows: list[tuple[str, str, dict | None]] = [
            ("DOCHEAD", "doc", {"docType": kind, "uuid": uid}),
            ("COMPONENT", "part", {"x": 100, "y": 100, "angle": 90, "layerId": 2}),
        ]
        rows.extend(
            ("ATTR", k, {"parentId": "part", "key": k, "value": v}) for k, v in props.items()
        )
        if kind == "PCB":
            for key in ("a", "b"):
                rows.append(
                    ("PAD_NET", json.dumps(["PAD_NET", "part", "1", key]), {"padNet": "GND"})
                )
            rows.append(("DOCHEAD", "foot", {"docType": "FOOTPRINT", "uuid": "foot"}))
            for key, x in [("a", 10), ("b", 20), ("deleted", 30)]:
                rows.append(("PAD", key, {"centerX": x, "centerY": 50, "num": "1"}))
            rows.append(("PAD", "deleted", None))
        lines = [
            json.dumps({"type": k, "id": key}) + "||" + (json.dumps(row) if row else "") + "|"
            for k, key, row in rows
        ]
        (hardware / name).write_text("\n".join(lines), encoding="utf8")
    assert easyeda.easyeda_check(manifest, netlist, hardware)["board"]["pads"] == 2
    sheet, board = easyeda.inspect_project(tmp_path, "demo")
    assert sheet and board
    points = board["pad_centers_mm"]["U1.1"]
    assert len(points) == 2 and points[0] == pytest.approx([3.81, 2.794])
    report = audit / "easyeda.json"
    evidence = {
        "files": fingerprints(tmp_path),
        "erc": [],
        "drc": {"state": "passed", "totalCount": 0, "failedItems": 0, "violations": []},
        "ratlines": {"items": [], "hasMore": False},
    }
    report.write_text(json.dumps(evidence))
    assert easyeda_report(tmp_path, "erc")["status"] == "pass"
    assert easyeda_report(tmp_path, "drc")["status"] == "pass"
    evidence["ratlines"] = {"items": [], "hasMore": True}
    report.write_text(json.dumps(evidence))
    assert easyeda_report(tmp_path, "drc")["status"] == "missing"
    (hardware / "P1.esch2").write_text("changed")
    assert easyeda_report(tmp_path, "erc")["status"] == "missing"


def test_easyeda_manufacturing_export(tmp_path: Path) -> None:
    """回归专业版四层板、UTF-16 坐标表、底面角度和同名物料错配。"""
    verified = {"status": "pass"}
    design = {
        "board": {
            "verification": verified,
            "copper_layers": [1, 2, 15, 16],
            "footprints": {"U1": {"origin_mm": [3, 8], "layer": 2, "angle": -90}},
        },
        "schematic": {
            "verification": verified,
            "components": {"U1": {"lcsc": "C1", "mpn": "IC"}},
        },
    }
    bom = "Quantity,Designator,Supplier Part,Manufacturer Part,Footprint\n1,U1,C1,IC,QFN\n"
    cpl = "Designator\tMid X\tMid Y\tLayer\tRotation\tFootprint\nU1\t3mm\t8mm\tB\t270\tQFN\n"
    (tmp_path / "bom.csv").write_text(bom, encoding="utf-8-sig")
    (tmp_path / "cpl.csv").write_text(cpl, encoding="utf-16")
    with ZipFile(tmp_path / "gerber.zip", "w") as archive:
        for ext in ("GTL", "GBL", "GTS", "GBS", "GKO", "G1", "G2"):
            archive.writestr(f"layer.{ext}", "%FSLAX45Y45*%\nM02*")
        archive.writestr("drill.DRL", ";TYPE=PLATED\nM48\nM30")
    assert check_easyeda_files(tmp_path, design) == (1, [])
    # 官方坐标表可能包含测试点，只有原生网表和采购表均排除时才免装。
    design["board"]["footprints"]["TP1"] = {"origin_mm": [6, 8], "layer": 1, "angle": 0}
    design["schematic"]["components"]["TP1"] = {"exclude_from_bom": True, "footprint_name": "TP"}
    points = cpl + "TP1\t6mm\t8mm\tT\t0\tTP\n"
    (tmp_path / "cpl.csv").write_text(points, encoding="utf-16")
    assert check_easyeda_files(tmp_path, design, {"TP1"}) == (1, [])
    assert check_easyeda_files(tmp_path, design)[1]
    (tmp_path / "cpl.csv").write_text(points.replace("6mm", "7mm"), encoding="utf-16")
    assert any("位置" in msg for msg in check_easyeda_files(tmp_path, design, {"TP1"})[1])
    (tmp_path / "cpl.csv").write_text(cpl.replace("8mm", "9mm"), encoding="utf-16")
    (tmp_path / "bom.csv").write_text(bom.replace("C1", "C2"), encoding="utf-8-sig")
    design["board"]["copper_layers"] = [1, 2]
    _, issues = check_easyeda_files(tmp_path, design)
    assert any("多余内层" in issue for issue in issues)
    assert any("原生位置" in issue for issue in issues)
    assert any("物料不符" in issue for issue in issues)
