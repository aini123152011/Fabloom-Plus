"""RP2040 两路 UART 和两路 PIO，使用 DMA 排空 PIO 接收 FIFO。"""

# ruff: noqa: F821
# asm_pio 在汇编期间将指令和寄存器名注入函数作用域。
import errno

from machine import UART, Pin
from rp2 import DMA, PIO, StateMachine, asm_pio
from uctypes import addressof

RING_BITS = 12
CAPACITY = 1 << RING_BITS
TRANSFERS = 1 << 29


@asm_pio(in_shiftdir=PIO.SHIFT_RIGHT, fifo_join=PIO.JOIN_RX)
def receive():
    """八倍频接收 8N1，停止位错误时丢弃该帧并等待空闲。"""
    label("start")
    wait(0, pin, 0)
    set(x, 7)[10]
    label("bits")
    in_(pins, 1)
    jmp(x_dec, "bits")[6]
    jmp(pin, "valid")
    wait(1, pin, 0)
    jmp("start")
    label("valid")
    push()


@asm_pio(
    out_init=PIO.OUT_HIGH,
    sideset_init=PIO.OUT_HIGH,
    out_shiftdir=PIO.SHIFT_RIGHT,
    fifo_join=PIO.JOIN_TX,
)
def transmit():
    """等待数据时保持高电平，每位持续八个周期，低位先发。"""
    pull().side(1)[7]
    set(x, 7).side(0)[7]
    label("bits")
    out(pins, 1)
    jmp(x_dec, "bits")[6]


class HardwarePort:
    """带中断接收缓冲的硬件 UART。

    Attributes:
        uart: UART0 或 UART1 实例。
    """

    def __init__(self, index, tx, rx, baud):
        """启用默认 8N1 和空闲上拉。

        Args:
            index: UART 控制器编号。
            tx: 发送 GPIO。
            rx: 接收 GPIO。
            baud: 每秒比特数。
        """
        self.uart = UART(
            index,
            baudrate=baud,
            tx=Pin(tx),
            rx=Pin(rx, Pin.IN, Pin.PULL_UP),
            timeout=0,
            timeout_char=0,
            rxbuf=CAPACITY,
            txbuf=256,
        )

    def discard(self):
        """只清除调用瞬间已排队的字节，持续输入时也能及时返回。"""
        count = self.uart.any()
        if count:
            self.uart.read(count)

    def read(self, limit):
        """取出当前可用的串口数据。

        Args:
            limit: 最多读取字节数。

        Returns:
            字节串，空闲时返回 None。
        """
        count = min(limit, self.uart.any())
        return self.uart.read(count) if count else None

    def write(self, data):
        """发送一小块数据，避免等待 FIFO 空闲。

        Args:
            data: 待发字节串。

        Returns:
            实际接纳字节数。
        """
        if not self.uart.txdone():
            return 0
        return self.uart.write(data[:16]) or 0


class PioPort:
    """使用 PIO0 两台状态机和一个 DMA 通道实现一路全双工串口。

    Attributes:
        rx: 接收状态机。
        tx: 发送状态机。
        storage: 为地址对齐预留空间的缓冲区，DMA 活动期间必须保留。
        ring: 地址对齐后的环形窗口。
        dma: 按接收请求搬运单字节的 DMA 通道。
        consumed: 当前 DMA 批次中已经消耗的字节数。
    """

    def __init__(self, index, tx, rx, baud):
        """分配连续的 RX 和 TX 状态机，使用 DMA 写地址自动回绕。

        Args:
            index: PIO 串口序号，取 0 或 1。
            tx: 发送 GPIO。
            rx: 接收 GPIO。
            baud: 每秒比特数。
        """
        sm = index * 2
        input_pin = Pin(rx, Pin.IN, Pin.PULL_UP)
        output_pin = Pin(tx)
        self.rx = StateMachine(sm, receive, freq=baud * 8, in_base=input_pin, jmp_pin=input_pin)
        self.tx = StateMachine(
            sm + 1, transmit, freq=baud * 8, out_base=output_pin, sideset_base=output_pin
        )
        self.storage = bytearray(2 * CAPACITY)
        offset = -addressof(self.storage) & (CAPACITY - 1)
        self.ring = memoryview(self.storage)[offset : offset + CAPACITY]
        self.dma = DMA()
        self.consumed = 0
        # RP2040 PIO0 RXF0 从 0x50200020 起，右移八次后有效字节在 31:24。
        control = self.dma.pack_ctrl(
            size=0,
            inc_read=False,
            inc_write=True,
            ring_sel=True,
            ring_size=RING_BITS,
            treq_sel=4 + sm,
        )
        self.dma.config(
            read=0x50200023 + 4 * sm, write=self.ring, count=TRANSFERS, ctrl=control, trigger=True
        )
        self.rx.active(1)
        self.tx.active(1)

    def _advance(self):
        """批次恰好绕整圈后续传，保留末尾尚未读取的数据。

        Returns:
            当前批次已经写入的字节数。
        """
        remaining = self.dma.count
        if remaining == 0:
            self.consumed -= TRANSFERS
            self.dma.config(count=TRANSFERS, trigger=True)
            return 0
        return TRANSFERS - remaining

    def discard(self):
        """跳过离线数据，不复制历史内容。"""
        self.consumed = self._advance()

    def read(self, limit):
        """读取本圈连续的数据，跨边界的尾段留待下一轮。

        Args:
            limit: 本轮读取上限，单位为字节。

        Returns:
            接收字节串或 None。

        Raises:
            OSError: DMA 已覆盖未读数据，通知上层断开本路。
        """
        available = self._advance() - self.consumed
        if not available:
            return None
        start = self.consumed & (CAPACITY - 1)
        size = min(available, limit, CAPACITY - start)
        block = bytes(self.ring[start : start + size])
        if self._advance() - self.consumed > CAPACITY:
            self.discard()
            raise OSError(errno.EIO)
        self.consumed += size
        return block

    def write(self, data):
        """只写入已知的 FIFO 空位。

        Args:
            data: 待发字节串。

        Returns:
            实际进入发送 FIFO 的字节数。
        """
        count = min(len(data), 8 - self.tx.tx_fifo())
        for value in data[:count]:
            self.tx.put(value)
        return count
