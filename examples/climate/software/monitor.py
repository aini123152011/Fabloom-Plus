"""从串口、标准输入或 UDP 接收温湿度数据，按到达时间输出 CSV。"""

import argparse
import csv
import json
import math
import socket
import sys
from collections.abc import Iterator
from datetime import UTC, datetime


def serial_lines(device: str) -> Iterator[bytes]:
    """按 115200 bit/s、8N1 读取 UART0，遇到超长行时丢弃到换行符为止。

    Args:
        device: 系统串口名称，例如 COM5。

    Yields:
        以换行结束的完整帧，每帧最多 1024 字节。

    Raises:
        OSError: 缺少 pyserial、打开串口失败或设备断开。
    """
    try:
        import serial
    except ImportError as exc:
        raise OSError("串口采集需要安装 pyserial。") from exc
    with serial.Serial(device, baudrate=115200, bytesize=8, parity="N", stopbits=1) as stream:
        discard = False
        while True:
            chunk = stream.read_until(size=1024)
            if not chunk:
                raise OSError(f"串口 {device} 已断开。")
            if not chunk.endswith(b"\n"):
                if not discard:
                    print("跳过超长串口帧", file=sys.stderr)
                discard = True
            elif discard:
                discard = False
            else:
                yield chunk


def samples(port: int | None, device: str | None = None) -> Iterator[bytes]:
    """读取单条 JSON 记录。

    Args:
        port: UDP 监听端口，未指定串口和端口时读取标准输入。
        device: 串口名称，默认不打开串口。

    Yields:
        一个串口文本行或一个 UDP 数据报。

    Raises:
        OSError: 输入设备不可用或接收失败。
    """
    if device is not None:
        yield from serial_lines(device)
        return
    if port is None:
        yield from sys.stdin.buffer
        return
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("", port))
        while True:
            yield receiver.recv(65535)


def parse(line: bytes) -> tuple[int, float, float]:
    """校验协议版本、序号与测量值。

    Args:
        line: 单条 UTF-8 记录。

    Returns:
        序号、摄氏温度和相对湿度。

    Raises:
        ValueError: 帧无效、测量值越界或设备报告异常。
    """
    data = json.loads(line.decode("utf-8"))
    if (
        not isinstance(data, dict)
        or type(data.get("v")) is not int
        or data["v"] != 1
        or "error" in data
    ):
        raise ValueError("收到设备诊断或未知帧")
    seq = data.get("seq")
    if type(seq) is not int or not 0 <= seq <= 65535:
        raise ValueError("序号超出范围")
    for key, low, high in [("temp_c", -45, 130), ("rh_pct", 0, 100)]:
        value = data.get(key)
        if type(value) not in (float, int) or not low <= value <= high or not math.isfinite(value):
            raise ValueError(f"无效测量值 {key}")
    return seq, data["temp_c"], data["rh_pct"]


def main() -> None:
    """写出带 UTC 时间戳的数据，诊断单独送到标准错误流。"""
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--udp", type=int, help="UDP 监听端口，默认从标准输入逐行读取")
    source.add_argument("--serial", help="板端 UART0 对应的串口，例如 COM5")
    options = parser.parse_args()
    if options.udp is not None and not 1 <= options.udp <= 65535:
        parser.error("UDP 端口应为 1 到 65535。")
    output = csv.writer(sys.stdout, lineterminator="\n")
    output.writerow(["utc", "seq", "temp_c", "rh_pct"])
    sys.stdout.flush()
    try:
        for line in samples(options.udp, options.serial):
            try:
                measurement = parse(line)
            except (ValueError, RecursionError) as error:
                print(f"跳过异常帧，{error}", file=sys.stderr)
                continue
            output.writerow([datetime.now(UTC).isoformat(), *measurement])
            sys.stdout.flush()
    except OSError as exc:
        parser.exit(2, f"采集中断，{exc}\n")
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
