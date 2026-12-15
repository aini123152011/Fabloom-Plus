"""在 ESP32-C3 的 MicroPython 运行时采样并通过 UART 和可选 UDP 输出。"""

import json
import socket
import time

import network
from machine import I2C, Pin
from pins import LED, SCL, SDA
from sensor import decode


def destination(options):
    """在启用射频前验证配置，避免错误地址中断串口采集。

    Args:
        options: 从设备本地读取的无线网络配置。

    Returns:
        接收端 IPv4 点分地址与 UDP 端口，端口默认为 51440。

    Raises:
        ValueError: 网络名、口令类型、地址或端口无效。
    """
    if not isinstance(options, dict):
        raise ValueError("无线配置必须为对象")
    ssid = options.get("ssid")
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode()) <= 32:
        raise ValueError("网络名长度无效")
    if not isinstance(options.get("password"), str):
        raise ValueError("无线口令必须为字符串")
    host = options.get("host")
    parts = host.split(".") if isinstance(host, str) else []
    if len(parts) != 4:
        raise ValueError("接收地址需要四段 IPv4 数字")
    for part in parts:
        if (
            not 1 <= len(part) <= 3
            or not part.isdigit()
            or int(part) > 255
            or str(int(part)) != part
        ):
            raise ValueError("接收地址格式无效")
    port = options.get("port", 51440)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("接收端口越界")
    return host, port


def connect():
    """根据设备本地配置启动无线连接，缺少配置时只使用串口。

    Returns:
        无线接口、UDP 套接字、目标地址组成的元组，串口模式返回空值。

    Raises:
        OSError: 无线接口或 UDP 套接字初始化失败。
        ValueError: 配置文件或接收端参数无效。
    """
    try:
        with open("wifi.json") as file:
            options = json.load(file)
    except OSError:
        return None
    receiver = destination(options)
    interface = network.WLAN(network.STA_IF)
    interface.active(True)
    interface.connect(options["ssid"], options["password"])
    return (
        interface,
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM),
        receiver,
    )


def run():
    """采样周期为两秒，坏帧和 I²C 故障使用单独的诊断事件。"""
    bus = I2C(0, scl=Pin(SCL), sda=Pin(SDA), freq=100000)
    led = Pin(LED, Pin.OUT, value=0)
    try:
        wireless = connect()
    except (OSError, ValueError, KeyError, TypeError):
        wireless = None
        print(json.dumps({"v": 1, "error": "wifi_config"}))
    seq = 0
    while True:
        start = time.ticks_ms()
        record = {"v": 1, "seq": seq}
        try:
            bus.writeto(0x44, b"\xfd")
            time.sleep_ms(12)
            temp, rh = decode(bus.readfrom(0x44, 6))
            record.update({"temp_c": temp, "rh_pct": rh})
            led.on()
        except (OSError, ValueError):
            record["error"] = "sensor"
        payload = json.dumps(record)
        print(payload)
        if wireless and wireless[0].isconnected():
            try:
                wireless[1].sendto(payload.encode(), wireless[2])
            except OSError:
                print(json.dumps({"v": 1, "error": "udp"}))
        time.sleep_ms(40)
        led.off()
        seq = (seq + 1) % 65536
        time.sleep_ms(max(0, 2000 - time.ticks_diff(time.ticks_ms(), start)))


if __name__ == "__main__":
    run()
