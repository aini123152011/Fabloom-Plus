"""把可选的 SSD1306 128×32 屏刷新拆成短事务。"""

import framebuf
from machine import I2C, Pin


class Display:
    """四行网络状态屏，仅状态变化时刷新。

    Attributes:
        bus: 屏幕所在的 I²C 总线，缺屏时为 None。
        buffer: SSD1306 纵向单色帧缓存。
        canvas: MicroPython 内置字体绘制目标。
        cursor: 下一次要刷出的字节偏移。
        state: 最近绘制的 IPv4 地址和活动会话标志。
    """

    def __init__(self):
        """初始化 J7 上的 0x3C 屏，缺屏或线路异常时继续无屏运行。"""
        self.buffer = bytearray(512)
        self.canvas = framebuf.FrameBuffer(self.buffer, 128, 32, framebuf.MONO_VLSB)
        self.cursor = len(self.buffer)
        self.state = None
        try:
            self.bus = I2C(1, scl=Pin(27), sda=Pin(26), freq=100000, timeout=3000)
            self.bus.writeto(
                0x3C,
                bytes(
                    (
                        0,
                        0xAE,
                        0xD5,
                        0x80,
                        0xA8,
                        31,
                        0xD3,
                        0,
                        0x40,
                        0x8D,
                        0x14,
                        0x20,
                        0,
                        0xA1,
                        0xC8,
                        0xDA,
                        2,
                        0x81,
                        0x50,
                        0xD9,
                        0xF1,
                        0xDB,
                        0x30,
                        0xA4,
                        0xA6,
                        0xAF,
                    )
                ),
            )
        except OSError:
            self.bus = None

    def update(self, address, active):
        """准备新画面，最长 IPv4 地址独占一行。

        Args:
            address: 当前 IPv4 字符串，等待网络时为空。
            active: 四路会话是否已连接的布尔序列。
        """
        if self.bus is None or self.state == (address, active):
            return
        self.state = (address, active)
        self.canvas.fill(0)
        self.canvas.text("SERIAL4  ONLINE" if address else "SERIAL4  WAIT", 0, 0)
        self.canvas.text(address or "LINK / IP", 0, 8)
        self.canvas.text("TCP 4001-4004", 0, 16)
        ports = " ".join(str(i + 1) if flag else "-" for i, flag in enumerate(active))
        self.canvas.text("COM " + ports, 0, 24)
        self.cursor = 0

    def step(self):
        """每轮至多发送 16 个图像字节，拔屏后停止访问总线。"""
        if self.bus is None or self.cursor == len(self.buffer):
            return
        try:
            if not self.cursor:
                self.bus.writeto(0x3C, b"\x00\x21\x00\x7f\x22\x00\x03")
            self.bus.writeto(0x3C, b"\x40" + self.buffer[self.cursor : self.cursor + 16])
            self.cursor += 16
        except OSError:
            self.bus = None
