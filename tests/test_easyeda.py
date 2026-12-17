"""专业版网表完整性及板图同号焊盘回归。"""

import json
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

from fabloom import integration
from fabloom.adapters import easyeda
from fabloom.easyeda_revision import revise_easyeda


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
