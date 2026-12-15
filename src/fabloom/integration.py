"""检查本地开发环境并为指定的工作区安装 Agent Skills。"""

import asyncio
import platform
import shutil
import sys
from pathlib import Path
from typing import Literal

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from . import __version__
from .adapters.kicad import executable, run
from .adapters.kicad.author import connection
from .agents import MCP_ARGS


def skill_root() -> Path:
    """定位安装包或开发目录中的技能源文件。

    Returns:
        含各个技能子目录的路径。
    """
    package = Path(__file__).resolve().parent
    bundled = package / "skills"
    return bundled if bundled.is_dir() else package.parents[1] / "skills"


def install_skills(workspace: Path) -> dict:
    """将项目技能安装到通用技能发现目录，检测同名本地修改。

    Args:
        workspace: 要使用技能的工作区。

    Returns:
        已安装技能名称及目录。

    Raises:
        ValueError: 未找到内置技能或已有技能与当前版本冲突。
    """
    target = workspace.resolve() / ".agents/skills"
    sources = sorted(skill_root().glob("fabloom-*/SKILL.md"))
    if not sources:
        raise ValueError("当前安装缺少内置技能。")
    for source in sources:
        dest = target / source.parent.name
        if dest.exists() and (
            not (dest / source.name).is_file()
            or (dest / source.name).read_bytes() != source.read_bytes()
        ):
            raise ValueError(f"检测到已有技能内容不同，请先核对 {dest}")
    target.mkdir(parents=True, exist_ok=True)
    for source in sources:
        dest = target / source.parent.name
        if not dest.exists():
            shutil.copytree(source.parent, dest)
    return {"directory": str(target), "skills": [s.parent.name for s in sources]}


async def probe(server: Path | None) -> dict:
    """连接本机 KiCad 服务并读取能力清单。

    Args:
        server: 可选的服务脚本路径。

    Returns:
        服务器标识、版本以及绘图工具的可用性。
    """
    async with connection(server) as (_, capabilities):
        return capabilities


async def probe_core() -> dict:
    """从当前解释器独立启动 Fabloom stdio 并验证实际业务调用。

    Returns:
        服务名、实际工具数量和只读调用结果。

    Raises:
        ValueError: 协议握手失败、工具缺失或只读调用无效。
    """
    params = StdioServerParameters(command=sys.executable, args=MCP_ARGS)
    try:
        async with (
            asyncio.timeout(30),
            stdio_client(params) as streams,
            ClientSession(*streams) as session,
        ):
            info = await session.initialize()
            tools = {tool.name for tool in (await session.list_tools()).tools}
            reply = await session.call_tool("get_design_rules", {"stage": "pcb"})
            if (
                info.serverInfo.name != "fabloom"
                or reply.isError
                or not reply.structuredContent
                or not {"inspect_design", "assess_product", "get_design_rules"} <= tools
            ):
                raise ValueError("服务标识、工具或规则调用无效。")
            return {"status": "pass", "server": info.serverInfo.name, "tools": len(tools)}
    except Exception as exc:
        raise ValueError(f"Fabloom MCP 自检失败，{exc}") from exc


def doctor(server: Path | None = None, profile: Literal["core", "kicad"] = "kicad") -> dict:
    """诊断命令行工具及 MCP 接入条件。

    Args:
        server: 可选的 KiCad MCP 入口。
        profile: 默认检查 KiCad 绘图能力，core 只要求内置技能和 Fabloom 服务可用。

    Returns:
        实测版本、可用技能、工具清单及缺失项。
    """
    result: dict = {
        "fabloom": __version__,
        "python": platform.python_version(),
        "profile": profile,
        "uv": shutil.which("uv"),
        "node": shutil.which("node"),
        "easyeda": shutil.which("easyeda"),
        "skills": sorted(p.parent.name for p in skill_root().glob("*/SKILL.md")),
        "ngspice": shutil.which("ngspice"),
        "status": "pass",
    }
    try:
        result["fabloom_mcp"] = asyncio.run(probe_core())
    except ValueError as exc:
        result["fabloom_mcp"] = {"status": "missing", "reason": str(exc)}
    if not result["skills"] or result["fabloom_mcp"]["status"] != "pass":
        result["status"] = "missing"
    if profile == "core":
        return result
    try:
        result["cli"] = str(executable())
        result["kicad"] = run("version")
        result["mcp"] = asyncio.run(probe(server))
        if result["mcp"]["missing"] or not result["kicad"].startswith("10."):
            result["status"] = "missing"
    except (ValueError, OSError) as exc:
        result.update(status="missing", reason=str(exc))
    return result
