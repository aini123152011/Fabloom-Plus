"""用真实回环 TCP、可控串口和原生绘图接口覆盖 Serial4 的关键边界。"""

import asyncio
import json
import socket
import sys
import time
from contextlib import ExitStack, asynccontextmanager, closing
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
from unittest.mock import Mock

from fabloom.adapters.kicad import author
from fabloom.checks import Mechanical

ROOT = Path(__file__).resolve().parents[1] / "examples/serial4"
build = run_path(str(ROOT / "build.py"))
bridge = run_path(str(ROOT / "firmware/bridge.py"))
Channel, LIMIT = bridge["Channel"], bridge["LIMIT"]


class Port:
    """模拟串口输入，限制每次回发最多三个字节。

    Attributes:
        rx: 待取的串口字节。
        tx: 已接收的回发字节。
    """

    def __init__(self):
        """预置一段建连前就存在的输入。"""
        self.rx = bytearray(b"offline")
        self.tx = bytearray()

    def discard(self):
        """模拟清除接收缓冲。"""
        self.rx.clear()

    def read(self, limit):
        """消费尚未读走的输入。

        Args:
            limit: 单轮字节上限。

        Returns:
            当前块的字节。
        """
        block = self.rx[:limit]
        del self.rx[:limit]
        return block

    def write(self, data):
        """模拟发送 FIFO 短写。

        Args:
            data: 待发送的字节串。

        Returns:
            实际接纳的字节数。
        """
        self.tx.extend(data[:3])
        return len(data[:3])


def test_four_sessions():
    """四路并发传二进制，验证写权限、拒绝抢占、连接隔离和重连起点。"""
    with ExitStack() as stack:
        channels = [
            stack.enter_context(closing(Channel(Port(), i == 2, 0, "127.0.0.1"))) for i in range(4)
        ]

        def connect(channel):
            """建立一个真实的本机客户端。

            Args:
                channel: 监听端所在通道。

            Returns:
                随测试退出释放的套接字。
            """
            peer = socket.create_connection(channel.listener.getsockname(), timeout=2)
            return stack.enter_context(closing(peer))

        def run_until(done):
            """公平地推进四个连接，限定测试总等待时间。

            Args:
                done: 当前阶段完成谓词。
            """
            deadline = time.monotonic() + 3
            while not done():
                assert time.monotonic() < deadline
                for channel in channels:
                    channel.step()

        peers = [connect(channel) for channel in channels]
        run_until(lambda: all(c.client is not None for c in channels))
        payloads = [bytes([i]) + bytes(range(256)) * 16 for i in range(4)]
        for channel, payload, peer in zip(channels, payloads, peers, strict=True):
            channel.serial.rx.extend(payload)
            peer.sendall(b"command\x00\xff")
        run_until(
            lambda: (
                all(not c.serial.rx and not c.outgoing for c in channels)
                and len(channels[2].serial.tx) == 9
            )
        )
        for peer, payload in zip(peers, payloads, strict=True):
            with peer.makefile("rb") as stream:
                assert stream.read(len(payload)) == payload
        assert [c.serial.tx for c in channels] == [b"", b"", b"command\x00\xff", b""]
        second = connect(channels[0])
        channels[0].step()
        assert second.recv(1) == b""
        peers[0].close()
        run_until(lambda: channels[0].client is None)
        channels[0].serial.rx.extend(b"stale")
        fresh = connect(channels[0])
        run_until(lambda: channels[0].client is not None)
        channels[0].serial.rx.extend(b"live")
        channels[0].step()
        assert fresh.recv(16) == b"live"
        channels[0].outgoing = bytearray(LIMIT)
        channels[0].serial.rx.extend(b"overflow")
        channels[0].step()
        assert channels[0].client is None and not channels[0].outgoing
        assert all(c.client is not None for c in channels[1:])


def test_serial4_contracts():
    """逐引脚复核四路 TX 焊桥、保护管、RX 和模块座，并保持机械锚点一致。"""
    mechanical = Mechanical.model_validate_json((ROOT / "contracts/mechanical.json").read_bytes())
    drawing = build["schematic"](mechanical)
    layout = build["board"](mechanical)
    pins = json.loads((ROOT / "contracts/pinmap.json").read_bytes())["pins"]
    for pin in pins:
        assert pin["pin"] in drawing.nets[pin["net"]]
    for ref, anchor in mechanical.anchors.items():
        assert layout.place[ref].at == (anchor.x_mm, anchor.y_mm)
    for n in range(1, 5):
        assert drawing.nets[f"/TX{n}"] == [f"J1.{5 * n - 4}", f"JP{n}.1"]
        assert drawing.nets[f"/EN{n}"] == [f"JP{n}.2", f"R{2 * n - 1}.1"]
        assert drawing.nets[f"/RX{n}"] == [f"J1.{5 * n - 3}", f"R{2 * n}.1"]
        assert not mechanical.stencil[f"JP{n}"].openings
        for pin, role in enumerate(("TX", "RX"), 1):
            number = 2 * n - 2 + pin
            assert set(drawing.nets[f"/COM{n}_{role}"]) == {
                f"J{n + 2}.{pin}",
                f"D{number}.1",
                f"R{number}.2",
            }
            assert f"D{number}.2" in drawing.nets["GND"]


def test_optional_display_and_firmware_pins(monkeypatch):
    """核对固件 GPIO、默认只读、无屏启动、换址和拔屏降级。

    Args:
        monkeypatch: 提供主机侧的 I²C、帧缓冲及网络替身。
    """
    firmware = ROOT / "firmware"
    bus = Mock()
    machine = SimpleNamespace(I2C=Mock(return_value=bus), Pin=int)
    canvas = Mock()
    framebuf = SimpleNamespace(FrameBuffer=Mock(return_value=canvas), MONO_VLSB=0)
    monkeypatch.setitem(sys.modules, "machine", machine)
    monkeypatch.setitem(sys.modules, "framebuf", framebuf)
    display = run_path(str(firmware / "display.py"))["Display"]
    monkeypatch.setitem(sys.modules, "display", SimpleNamespace(Display=display))
    monkeypatch.setitem(sys.modules, "network", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "ports", SimpleNamespace(HardwarePort=Port, PioPort=Port))
    monkeypatch.setitem(sys.modules, "bridge", SimpleNamespace(Channel=Channel))
    settings = run_path(str(firmware / "main.py"))
    pins = json.loads((ROOT / "contracts/pinmap.json").read_bytes())["pins"]
    gpio = {p["role"]: p["gpio"] for p in pins if "gpio" in p}
    assert settings["PINS"] == tuple((gpio[f"tx{i}"], gpio[f"rx{i}"]) for i in range(1, 5))
    assert settings["ALLOW_TX"] == (False,) * 4
    assert settings["BAUD"] == (115200,) * 4
    bus.writeto.side_effect = OSError("无屏")
    offline = display()
    offline.update("", (False,) * 4)
    offline.step()
    assert offline.bus is None
    bus.writeto.side_effect = None
    panel = display()
    machine.I2C.assert_called_with(1, scl=gpio["scl"], sda=gpio["sda"], freq=100000, timeout=3000)
    active = (True, False, True, False)
    panel.update("192.168.100.101", active)
    canvas.text.assert_any_call("192.168.100.101", 0, 8)
    canvas.text.assert_any_call("COM 1 - 3 -", 0, 24)
    bus.reset_mock()
    for _ in range(32):
        panel.step()
    assert panel.cursor == 512
    assert all(req.args[0] == 0x3C and len(req.args[1]) <= 17 for req in bus.writeto.call_args_list)
    panel.update("192.168.100.101", active)
    assert panel.cursor == 512
    panel.update("192.168.100.102", active)
    assert panel.cursor == 0
    bus.writeto.side_effect = OSError("拔屏")
    panel.step()
    assert panel.bus is None


def test_mechanical_pin_lookup(tmp_path, monkeypatch):
    """仅跳过纯机械孔的坐标查询，保留接地孔和实体器件的核验。

    Args:
        tmp_path: 模拟绘图目录。
        monkeypatch: 仅替换 KiCad MCP 请求边界。
    """
    queried = []

    @asynccontextmanager
    async def connection(_server):
        """提供具备完整能力的模拟会话。

        Args:
            _server: 默认服务入口。

        Yields:
            无需外部进程的会话与工具信息。
        """
        yield None, {"missing": [], "available": []}

    async def call(_session, tool, **kwargs):
        """模拟只有接地孔才具备电气引脚的 KiCad 服务。

        Args:
            _session: 模拟会话。
            tool: 调用名。
            **kwargs: 组件与绘图属性。

        Returns:
            引脚位置或空响应。
        """
        if tool == "get_schematic_pin_locations":
            ref = kwargs["reference"]
            queried.append(ref)
            return f"Pin 1 GND: x={10 if ref == 'H2' else 20}, y=10"
        return ""

    monkeypatch.setattr(author, "connection", connection)
    monkeypatch.setattr(author, "call", call)
    parts = [
        author.Part(
            reference=f"H{i}",
            symbol="Mechanical:MountingHole" + ("_Pad" if i > 1 else ""),
            value="M2",
            at=(i * 10, 10),
        )
        for i in range(1, 4)
    ]
    plan = author.Drawing(parts=parts, wires=[["H2.1", "H3.1"]], nets={"GND": ["H2.1", "H3.1"]})
    asyncio.run(author.draw(tmp_path, "holes", plan))
    assert queried == ["H2", "H3"]
