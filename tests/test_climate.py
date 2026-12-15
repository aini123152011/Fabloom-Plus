"""温湿度板的跨端帧格式、机械改版与制造回归检查。"""

import csv
import json
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from zipfile import ZipFile

import pytest
import serial

from fabloom.adapters.kicad.read import digest
from fabloom.checks import validate_contracts
from fabloom.production import manufacture, verify_release
from fabloom.project import compare_design
from fabloom.simulation import simulate
from fabloom.sourcing import estimate_cost
from fabloom.stencil import check_stencil

ROOT = Path(__file__).resolve().parents[1] / "examples/climate"
KICAD = pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad 10"
)


def test_protocol() -> None:
    """将固件真实解码结果送入上位机，检查坏帧隔离与可用样本。"""
    sensor = runpy.run_path(str(ROOT / "firmware/sensor.py"))
    assert sensor["crc8"](b"\xbe\xef") == 0x92
    frame = (
        b"\x66\x66"
        + bytes([sensor["crc8"](b"\x66\x66")])
        + b"\x80\x00"
        + bytes([sensor["crc8"](b"\x80\x00")])
    )
    temp, rh = sensor["decode"](frame)
    assert (temp, rh) == (25, 56.5)
    with pytest.raises(ValueError):
        sensor["decode"](frame[:-1])
    with pytest.raises(ValueError):
        sensor["decode"](frame[:2] + bytes([frame[2] ^ 1]) + frame[3:])
    sample = json.dumps({"v": 1, "seq": 65535, "temp_c": temp, "rh_pct": rh})
    parse = runpy.run_path(str(ROOT / "software/monitor.py"))["parse"]
    for version in (True, 1.0, "1", None):
        with pytest.raises(ValueError):
            parse(json.dumps({**json.loads(sample), "v": version}).encode())
    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(ROOT / "software/monitor.py")],
        input='boot\n{"v":1,"error":"sensor"}\n' + sample + "\n",
        capture_output=True,
        text=True,
        encoding="utf8",
        check=True,
    )
    assert len(result.stderr.splitlines()) == 2
    assert len(result.stdout.splitlines()) == 2
    assert result.stdout.strip().endswith(",65535,25.0,56.5")


def test_uart_disconnect(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    """用真实串口回环隔离启动日志和超长帧，并在断开后关闭端口。

    Args:
        monkeypatch: 用本地 pyserial 回环替代物理串口。
        capsys: 捕获独立的数据流和诊断流。
    """
    stream = serial.serial_for_url("loop://", baudrate=115200, timeout=0.1)
    frame = b'{"v":1,"seq":0,"temp_c":25,"rh_pct":60}\r\n'
    stream.write(b"\xff\n" + b"x" * 1024 + frame + frame)
    factory = MagicMock(return_value=stream)
    monkeypatch.setattr(serial, "Serial", factory)
    monkeypatch.setattr(sys, "argv", ["monitor.py", "--serial", "COM5"])
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(ROOT / "software/monitor.py"), run_name="__main__")
    assert result.value.code == 2 and not stream.is_open
    factory.assert_called_once_with("COM5", baudrate=115200, bytesize=8, parity="N", stopbits=1)
    streams = capsys.readouterr()
    assert len(streams.out.splitlines()) == 2 and streams.out.strip().endswith(",0,25,60")
    assert "超长" in streams.err and "异常帧" in streams.err and "采集中断" in streams.err


def test_firmware_recovery(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    """模拟传感器断线后恢复，核对真实循环的样本序号及 Wi-Fi 参数边界。

    Args:
        monkeypatch: 模拟 MicroPython 设备外设和无等待时钟。
        capsys: 捕获固件 UART 输出。
    """
    firmware = ROOT / "firmware"
    monkeypatch.syspath_prepend(str(firmware))
    bus = MagicMock()
    monkeypatch.setitem(
        sys.modules, "machine", SimpleNamespace(I2C=lambda *a, **kw: bus, Pin=MagicMock())
    )
    monkeypatch.setitem(sys.modules, "network", SimpleNamespace())
    module = runpy.run_path(str(firmware / "main.py"))
    config = {"ssid": "测试", "password": "", "host": "192.168.1.7"}
    assert module["destination"](config) == (config["host"], 51440)
    for changes in (
        {"port": True},
        {"port": 0},
        {"port": 65536},
        {"host": "10.0.0.256"},
        {"host": "10.1"},
        {"ssid": "板" * 11},
    ):
        with pytest.raises(ValueError):
            module["destination"]({**config, **changes})
    clock = MagicMock()
    clock.ticks_diff.return_value = 45
    clock.ticks_ms.side_effect = [0, 45, 2000, 2045, StopIteration]
    run = module["run"]
    monkeypatch.setitem(run.__globals__, "time", clock)
    monkeypatch.setitem(run.__globals__, "connect", lambda: None)
    crc = runpy.run_path(str(firmware / "sensor.py"))["crc8"]
    frame = b"".join(word + bytes([crc(word)]) for word in (b"\x66\x66", b"\x80\x00"))
    bus.readfrom.side_effect = [OSError("掉线"), frame]
    with pytest.raises(StopIteration):
        run()
    fault, recovered = map(json.loads, capsys.readouterr().out.splitlines())
    assert fault == {"v": 1, "seq": 0, "error": "sensor"}
    assert recovered == {"v": 1, "seq": 1, "temp_c": 25.0, "rh_pct": 56.5}


@KICAD
def test_sensor_clearance_change() -> None:
    """用真实旧版快照验证铜区开缺口及重新保存时的图元乱序。"""
    delta = compare_design(ROOT, "20261214T131939Z-984cfdba")["changes"]
    assert set(delta) == {"files.hardware/climate.kicad_pcb", "board.zones"}
    for zone in delta["board.zones"]["after"]:
        assert [103.25, 72.4] in zone["outlines"][0]


@KICAD
def test_contract_drift(tmp_path: Path) -> None:
    """模拟接口偏移和 GPIO 写错，确保两个差异均能定位。

    Args:
        tmp_path: 隔离的产品目录。
    """
    root = shutil.copytree(
        ROOT,
        tmp_path / "product",
        ignore=shutil.ignore_patterns("audit", "production", "datasheets", "parts", ".mcp-backups"),
    )
    assert not validate_contracts(root)["issues"]
    pins = root / "contracts/pinmap.json"
    mapping = json.loads(pins.read_bytes())
    mapping["pins"][2]["gpio"] = 12
    pins.write_text(json.dumps(mapping), encoding="utf8")
    case = root / "contracts/mechanical.json"
    size = json.loads(case.read_bytes())
    size["anchors"]["J1"]["x_mm"] -= 3
    case.write_text(json.dumps(size), encoding="utf8")
    result = validate_contracts(root)
    assert result["status"] == "fail" and len(result["issues"]) == 2


@KICAD
def test_manufacturing(tmp_path: Path) -> None:
    """核对真实制造层、钻孔、BOM、CPL 和未报价项。

    Args:
        tmp_path: 新制造资料的暂存目录。
    """
    output = tmp_path / "production"
    result = manufacture(ROOT, output)
    assert result["assembly_count"] == 23
    assert estimate_cost(ROOT, 100)["per_board"] is None
    with ZipFile(output / "gerber.zip") as archive:
        assert archive.testzip() is None
        assert any(name.endswith(".drl") for name in archive.namelist())
    with (output / "cpl.csv").open(encoding="utf-8-sig") as stream:
        refs = {row["Designator"] for row in csv.DictReader(stream)}
    assert len(refs) == 23 and "J1" in refs and "U2" in refs and "TP1" not in refs
    assert verify_release(ROOT, output)["status"] == "pass"
    cpl = output / "cpl.csv"
    cpl.write_bytes(cpl.read_bytes().replace(b"J1,", b"TP1,"))
    manifest = output / "manifest.json"
    data = json.loads(manifest.read_bytes())
    data["files"]["cpl.csv"] = digest(cpl)
    data["contracts"] = {}
    data["assembly_count"] -= 1
    manifest.write_text(json.dumps(data), encoding="utf8")
    report = verify_release(ROOT, output)
    assert report["status"] == "fail" and len(report["issues"]) == 3
    assert any("cpl.csv" in issue for issue in report["issues"])


@KICAD
def test_hardware_only_release(tmp_path: Path) -> None:
    """仅启用硬件模块的旧工程仍能按机械契约导出和复验。

    Args:
        tmp_path: 隔离的工程和制造包目录。
    """
    root = tmp_path / "climate"
    shutil.copytree(ROOT / "hardware", root / "hardware")
    for name in ("spec.md", "decisions.md", "sourcing.json"):
        shutil.copyfile(ROOT / name, root / name)
    (root / "product.json").write_text('{"name":"climate","modules":["hardware"]}', encoding="utf8")
    (root / "contracts").mkdir()
    mechanical = json.loads((ROOT / "contracts/mechanical.json").read_bytes())
    del mechanical["stencil"]
    (root / "contracts/mechanical.json").write_text(json.dumps(mechanical), encoding="utf8")
    result = manufacture(root, root / "production")
    assert result["assembly_count"] == 23
    assert result["stencil"]["status"] == "manual_review"


def test_stencil(tmp_path: Path) -> None:
    """核对两种坐标原点，并向实际钢网注入重叠开窗和测试点误印。

    Args:
        tmp_path: 修改制造图层时使用的独立目录。
    """
    native = ROOT / "production/gerber.zip"
    for archive in (native, ROOT / "audit/easyeda/layers.zip"):
        result = check_stencil(ROOT, archive)
        assert result["status"] == "pass"
        assert result["counts"] == {"TP1": 0, "TP2": 0, "TP3": 0, "U3": 4}
    broken = tmp_path / "broken.zip"
    with ZipFile(native) as source, ZipFile(broken, "x") as target:
        for name in source.namelist():
            raw = source.read(name)
            if name.endswith("-F_Paste.gbr"):
                raw = raw.replace(
                    b"M02*", b"X102250000Y-73500000D03*\nX137000000Y-92500000D03*\nM02*"
                )
            target.writestr(name, raw)
    result = check_stencil(ROOT, broken)
    assert result["status"] == "fail" and result["counts"]["U3"] == 5
    assert result["counts"]["TP1"] == 1
    assert check_stencil(tmp_path, native)["status"] == "manual_review"
    broken.write_bytes(b"invalid")
    assert check_stencil(ROOT, broken)["status"] == "fail"


@pytest.mark.skipif(not shutil.which("ngspice"), reason="需要 Ngspice")
def test_model_limits(tmp_path: Path) -> None:
    """测量成功后注入缺失的测量名以验证回归保护。

    Args:
        tmp_path: 模型副本所在目录。
    """
    folder = shutil.copytree(ROOT / "simulation", tmp_path / "simulation")
    assert simulate(tmp_path, "climate")["status"] == "pass"
    (folder / "climate.json").write_text('{"metrics":{"absent":[0,1]}}', encoding="utf-8")
    assert simulate(tmp_path, "climate")["status"] == "fail"
