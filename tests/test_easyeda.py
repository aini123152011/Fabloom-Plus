"""专业版网表完整性及板图同号焊盘回归。"""

import subprocess

import pytest

from fabloom.adapters import easyeda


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


def test_invalid_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """拒绝缺少执行状态的响应，避免误判原生检查结果。

    Args:
        monkeypatch: 在测试作用域内替换 CLI 查询进程。
    """
    page = easyeda.Page(
        project="demo", document="page", components={"J1": "C1"}, pins={"J1.1": "VBUS"}
    )
    monkeypatch.setattr(easyeda.shutil, "which", lambda _: "easyeda")
    monkeypatch.setattr(
        easyeda.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess([], 0, b"[]")
    )
    with pytest.raises(ValueError, match="响应"):
        easyeda.invoke(page, "sch", "read")


def test_success_without_binding(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """原生检查成功时可省略绑定说明，当前文档仍须独立核对。

    Args:
        tmp_path: 测试清单目录。
        monkeypatch: 替换专业版只读请求。
    """
    page = easyeda.Page(
        project="demo", document="sch", board="pcb", components={"U1": "C7"}, pins={"U1.1": "GND"}
    )
    manifest = tmp_path / "page.json"
    manifest.write_text(page.model_dump_json(), encoding="utf8")
    part = {"designator": "U1", "uniqueId": "id", "supplierId": "C7"}
    current = {"uuid": "pcb", "documentType": "pcb"}
    responses = {
        "read": {
            "netlistAvailable": True,
            "check": {"passed": True},
            "components": [
                {**part, "componentType": "part", "pins": [{"number": "1", "net": "GND"}]}
            ],
        },
        "drc": {"passed": True},
        "document.current": current,
        "pcb.components.list": {
            "components": [{**part, "pads": [{"padNumber": "1", "net": "GND"}]}]
        },
        "pcb.drc.check": {"passed": True, "violations": []},
    }
    monkeypatch.setattr(easyeda, "invoke", lambda page, *args: responses[args[1]])
    assert easyeda.easyeda_check(manifest)["status"] == "pass"
    responses["drc"]["summary"] = {"warn": 1}
    assert easyeda.easyeda_check(manifest)["status"] == "manual_review"
    responses["drc"]["summary"] = {"error": 1}
    assert easyeda.easyeda_check(manifest)["status"] == "fail"
    responses["drc"]["summary"] = {}
    current["uuid"] = "another"
    assert easyeda.easyeda_check(manifest)["status"] == "fail"


def test_project_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    """同一页在另一个导入工程中出现时拒绝交叉读取。

    Args:
        monkeypatch: 模拟返回原始文档编号和其他工程编号的连接器。
    """
    page = easyeda.Page(
        project="副本",
        project_uuid="copy",
        document="sheet",
        components={"J1": "C1"},
        pins={"J1.1": "VBUS"},
    )
    response = (
        b'{"ok":true,"context":{"projectUuid":"original","documentUuid":"sheet"},"result":{}}'
    )
    monkeypatch.setattr(easyeda.shutil, "which", lambda _: "easyeda")
    monkeypatch.setattr(
        easyeda.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess([], 0, response),
    )
    with pytest.raises(ValueError, match="其他工程"):
        easyeda.invoke(page, "sch", "read")
