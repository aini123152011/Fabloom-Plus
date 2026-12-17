"""检查本地开发环境并为指定的工作区安装 Agent Skills。"""

import json
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Literal

from . import __version__
from .adapters.easyeda import INSTALL as EASYEDA_INSTALL
from .adapters.kicad import INSTALL as KICAD_INSTALL
from .adapters.kicad import executable, run


def skill_root() -> Path:
    """定位安装包或开发目录中的技能源文件。

    Returns:
        含各个技能子目录的路径。
    """
    package = Path(__file__).resolve().parent
    bundled = package / "skills"
    return bundled if bundled.is_dir() else package.parents[1] / "skills"


def skill_files() -> dict[str, bytes]:
    """收集每个技能的入口和可按需加载的参考资料。

    Returns:
        相对技能根目录的路径和发行内容，共用目录仅需写入一份。

    Raises:
        ValueError: 发行包缺少技能源文件。
    """
    root = skill_root()
    files = {}
    for entry in sorted(root.glob("fabloom-*/SKILL.md")):
        for path in (entry, *sorted((entry.parent / "references").rglob("*.md"))):
            files[path.relative_to(root).as_posix()] = path.read_bytes()
    if not files:
        raise ValueError("当前安装缺少内置技能。")
    return files


def install_skills(workspace: Path) -> dict:
    """将项目技能安装到通用技能发现目录，检测同名本地修改。

    Args:
        workspace: 要使用技能的工作区。

    Returns:
        已安装技能名称及目录。

    Raises:
        ValueError: 未找到内置技能或已有技能与当前版本冲突。
    """
    # 保留旧版 Python 导入入口，写入沿用工作区的链接检查和回滚机制。
    from .workspace import install_skill_files

    return install_skill_files(workspace)


def doctor(profile: Literal["core", "kicad", "easyeda", "lceda"] = "core") -> dict:
    """检查内置技能与规则，按需诊断用户安装的官方命令行工具。

    Args:
        profile: core 只检查工作台，kicad 检查 KiCad 10，easyeda 或 lceda 检查嘉立创专业版。

    Returns:
        诊断状态、工具路径及缺失时的官方安装指引。宿主连接状态单独报告。
    """
    from .checks import get_design_rules

    rules = get_design_rules(stage="pcb")["rules"]
    result: dict = {
        "fabloom": __version__,
        "python": platform.python_version(),
        "profile": profile,
        "uv": shutil.which("uv"),
        "node": shutil.which("node"),
        "skills": sorted(p.parent.name for p in skill_root().glob("fabloom-*/SKILL.md")),
        "ngspice": shutil.which("ngspice"),
        "rules": len(rules) if isinstance(rules, list) else 0,
        "status": "pass",
    }
    if not result["skills"] or not result["rules"]:
        result.update(status="missing", reason="请重新安装 Fabloom，补齐技能及工程规则。")
    if profile == "core":
        return result
    try:
        if profile == "kicad":
            result["cli"] = str(executable())
            result["kicad"] = run("version")
            if not result["kicad"].startswith("10."):
                raise ValueError(f"检测到 KiCad {result['kicad']}。{KICAD_INSTALL}")
        else:
            cli = shutil.which("lceda-pro")
            if not cli:
                raise ValueError(f"找不到 lceda-pro。{EASYEDA_INSTALL}")
            result["cli"] = cli
            response = subprocess.run([cli, "doctor"], capture_output=True, timeout=15)
            if response.returncode:
                raise ValueError("lceda-pro doctor 执行失败，请检查官方 CLI 安装。")
            data = json.loads(response.stdout)
            value = data.get("value") if isinstance(data, dict) and data.get("ok") is True else None
            if not isinstance(value, dict) or not isinstance(value.get("connected"), bool):
                raise ValueError("lceda-pro doctor 未返回有效的宿主连接状态。")
            result["connected"] = value["connected"]
            if not value["connected"]:
                result["hint"] = (
                    "官方 CLI 已安装。需要操作编辑器时请启动嘉立创 EDA 专业版，再执行 lceda-pro doctor。"
                )
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        result.update(status="missing", reason=str(exc))
    return result
