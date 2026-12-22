"""声明产品交付模块及其命令行名称。"""

from collections.abc import Iterable
from typing import Literal, get_args

ModuleName = Literal["hardware", "simulation", "firmware", "enclosure", "software"]
MODULES: tuple[ModuleName, ...] = get_args(ModuleName)
ARTIFACT_CONTRACTS = {
    "firmware": "pinmap.json",
    "enclosure": "mechanical.json",
    "software": "protocol.md",
}


def module_names(values: Iterable[str]) -> list[ModuleName]:
    """解析重复或逗号分隔的模块，沿用上位机目录名 software。

    Args:
        values: 用户指定的模块名称，允许 companion 别名。

    Returns:
        按产品定义顺序去重的模块。

    Raises:
        ValueError: 输入含空名称或未知模块。
    """
    requested = {part.strip().lower() for value in values for part in value.split(",")}
    if "companion" in requested:
        requested.remove("companion")
        requested.add("software")
    if unknown := requested.difference(MODULES):
        raise ValueError(f"未知模块 {sorted(unknown)}，可选 {', '.join(MODULES)}。")
    return [name for name in MODULES if name in requested]
