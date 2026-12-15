"""从原生校验过的契约生成温湿度板固件引脚常量及机械参数。"""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from fabloom.checks import validate_contracts
from fabloom.project import get_project_context, writer


def generate(root: Path) -> None:
    """在同一工程写锁中刷新设备使用的引脚映射。

    Args:
        root: 温湿度板根目录。

    Raises:
        ValueError: 契约冲突、证据不全或固件所需信号缺失。
    """
    with writer(root):
        report = validate_contracts(root)
        if report["status"] in ("fail", "missing"):
            raise ValueError(json.dumps(report, ensure_ascii=False))
        pins = get_project_context(root)["contracts"]["pinmap.json"]["pins"]
        lines = ['"""由引脚契约生成的 ESP32-C3 GPIO 编号。"""', ""]
        for role in ["scl", "sda", "led", "rx", "tx", "boot"]:
            selected = [p.get("gpio") for p in pins if p["role"] == role]
            if len(selected) != 1 or not isinstance(selected[0], int):
                raise ValueError(f"需要唯一的 {role} GPIO")
            lines.append(f"{role.upper()} = {selected[0]}")
        output = root / "firmware/pins.py"
        with NamedTemporaryFile(
            mode="w", dir=output.parent, delete=False, encoding="utf8", newline="\n"
        ) as stream:
            stream.write("\n".join(lines) + "\n")
        os.replace(stream.name, output)


if __name__ == "__main__":
    generate(Path(__file__).resolve().parent)
