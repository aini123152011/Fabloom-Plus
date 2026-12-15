"""核对 STM32F030 的原生引脚，交叉编译并检查可烧录映像。"""

import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from fabloom.checks import PinMap, validate_contracts


def build(project: Path) -> None:
    """使用 Zig 0.13.0 的 Clang 和 objcopy 构建无运行库的 Cortex-M0 固件。

    Args:
        project: 含原生工程、固件和引脚契约的采集板根目录。

    Raises:
        ValueError: 引脚不匹配、向量表异常或映像超出物理容量。
        subprocess.CalledProcessError: 编译、链接或格式转换失败。
    """
    pins = PinMap.model_validate_json((project / "contracts/pinmap.json").read_bytes())
    mapping = {p.pin: (p.net, p.gpio) for p in pins.pins if p.gpio is not None}
    expected = {
        "U1.6": ("/ADC0", 0),
        "U1.7": ("/ADC1", 1),
        "U1.17": ("/TX", 9),
        "U1.19": ("/SWDIO", 13),
        "U1.20": ("/SWCLK", 14),
    }
    if mapping != expected or validate_contracts(project)["status"] != "pass":
        raise ValueError("采集、串口或调试引脚与当前硬件契约不符。")
    folder = project / "firmware"
    zig = [sys.executable, "-m", "ziglang"]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        elf = Path(tmp) / "sampler.elf"
        binary = elf.with_suffix(".bin")
        subprocess.run(
            [
                *zig,
                "cc",
                "-target",
                "thumb-freestanding-eabi",
                "-mcpu=cortex_m0",
                "-Oz",
                "-ffreestanding",
                "-nostdlib",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-g0",
                "-Wl,-T,flash.ld",
                "-Wl,-e,reset_handler",
                "main.c",
                "-o",
                str(elf),
            ],
            cwd=folder,
            check=True,
        )
        subprocess.run([*zig, "objcopy", "-O", "binary", str(elf), str(binary)], check=True)
        image = binary.read_bytes()
        if not 192 < len(image) <= 16384:
            raise ValueError("固件映像尺寸超出 STM32F030F4 容量。")
        stack, *vectors = struct.unpack_from("<48I", image)
        header = elf.read_bytes()[:52]
        # Cortex-M0 使用小端 ELF32，调试器入口与上电复位向量必须指向同一 Thumb 地址。
        if (
            len(header) != 52
            or header[:7] != b"\x7fELF\x01\x01\x01"
            or struct.unpack_from("<H", header, 18)[0] != 40
            or struct.unpack_from("<I", header, 24)[0] != vectors[0]
        ):
            raise ValueError("ELF 头、目标架构或复位入口与烧录映像不符。")
        if stack != 0x20001000 or any(
            not address & 1 or not 0x080000C0 <= address < 0x08000000 + len(image)
            for address in vectors
        ):
            raise ValueError("初始栈指针或 Thumb 异常向量无效。")
        for path in (elf, binary):
            path.replace(folder / path.name)
        print(f"已核对 48 个向量，Flash 使用 {len(image)} / 16384 字节。")


if __name__ == "__main__":
    build(Path(__file__).resolve().parent)
