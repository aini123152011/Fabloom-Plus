"""在 MicroPython 与主机上共用 SHT40 高精度帧解码。"""


def crc8(data):
    """计算 Sensirion 字校验码，初值为 0xFF，多项式为 0x31。

    Args:
        data: 不含校验字节的两个原始数据字节。

    Returns:
        八位校验值。
    """
    result = 0xFF
    for byte in data:
        result ^= byte
        for _ in range(8):
            carry = result & 0x80
            result = (result << 1) & 0xFF
            if carry:
                result ^= 0x31
    return result


def decode(frame):
    """解析传感器读数并把湿度限幅到物理范围。

    Args:
        frame: 由温度、湿度及各自校验字节组成的六字节帧。

    Returns:
        摄氏温度和百分比相对湿度组成的二元组。

    Raises:
        ValueError: 长度错误或任一数据字校验失败。
    """
    if len(frame) != 6 or crc8(frame[:2]) != frame[2] or crc8(frame[3:5]) != frame[5]:
        raise ValueError("SHT40 数据帧校验失败")
    temperature = -45 + 175 * ((frame[0] << 8) | frame[1]) / 65535
    humidity = -6 + 125 * ((frame[3] << 8) | frame[4]) / 65535
    return round(temperature, 2), round(min(100, max(0, humidity)), 2)
