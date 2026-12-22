"""定位源码树或发行包中的技能和参考资料。"""

from pathlib import Path


def skill_root() -> Path:
    """定位安装包或开发目录中的技能源文件。

    Returns:
        含各个技能子目录的路径。
    """
    package = Path(__file__).resolve().parents[1]
    bundled = package / "skills"
    return bundled if bundled.is_dir() else package.parents[1] / "skills"


def skill_names() -> list[str]:
    """列出工作台中具有技能入口的目录。

    Returns:
        按名称排序的技能列表，资源缺失时为空。
    """
    return sorted(entry.parent.name for entry in skill_root().glob("fabloom-*/SKILL.md"))


def skill_files() -> dict[str, bytes]:
    """收集每个技能的入口和可按需加载的参考资料。

    Returns:
        相对技能根目录的路径和发行内容，共用目录仅需写入一份。

    Raises:
        ValueError: 发行包缺少技能源文件。
    """
    root = skill_root()
    files = {}
    for name in skill_names():
        entry = root / name / "SKILL.md"
        for path in (entry, *sorted((entry.parent / "references").rglob("*.md"))):
            files[path.relative_to(root).as_posix()] = path.read_bytes()
    if not files:
        raise ValueError("当前安装缺少内置技能。")
    return files
