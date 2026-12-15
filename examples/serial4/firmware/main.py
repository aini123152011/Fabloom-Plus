"""W5500-EVB-Pico 启动入口，DHCP 或固定地址，四路原始 TCP 服务。"""

import time

import network
from bridge import Channel
from display import Display
from ports import HardwarePort, PioPort

ALLOW_TX = (False, False, False, False)
BAUD = (115200, 115200, 115200, 115200)
# 固定地址时填入本机 IPv4、子网掩码、网关和 DNS 组成的四元组。
STATIC_IPV4 = None
PINS = ((0, 1), (4, 5), (8, 9), (12, 13))


def serve():
    """网线断开和换址时清空旧会话，恢复后重建监听。"""
    ports = []
    for i, pair in enumerate(PINS):
        driver = HardwarePort if i < 2 else PioPort
        ports.append(driver(i % 2, pair[0], pair[1], BAUD[i]))
    screen = Display()
    nic = network.WIZNET5K()
    nic.active(True)
    if STATIC_IPV4:
        nic.ifconfig(STATIC_IPV4)
    channels = []
    address = ""
    check = time.ticks_ms()
    try:
        while True:
            now = time.ticks_ms()
            try:
                if time.ticks_diff(now, check) >= 0:
                    check = time.ticks_add(now, 250)
                    current = nic.ifconfig()[0] if nic.isconnected() else ""
                    if current != address:
                        for channel in channels:
                            channel.close()
                        channels = []
                        address = current
                        print("Serial4", address or "offline")
                    if address and not channels:
                        for i, port in enumerate(ports):
                            channels.append(Channel(port, ALLOW_TX[i], 4001 + i))
                    screen.update(
                        address, tuple(ch.client is not None for ch in channels) or (False,) * 4
                    )
                for channel in channels:
                    channel.step()
                if not channels:
                    for port in ports:
                        port.discard()
                    time.sleep_ms(2)
                screen.step()
            except OSError:
                for channel in channels:
                    channel.close()
                channels = []
                address = ""
                screen.update(address, (False,) * 4)
                check = time.ticks_add(now, 1000)
    finally:
        for channel in channels:
            channel.close()


if __name__ == "__main__":
    serve()
