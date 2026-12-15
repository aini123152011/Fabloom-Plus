"""Fabloom 命令行入口，输出 UTF-8 JSON 供终端和 AI 客户端读取。"""

import json
import os
import sys
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Annotated, Any, Literal
from xml.etree.ElementTree import ParseError

import typer
from pydantic import ValidationError
from rich.console import Console

from . import __version__, workspace
from .acceptance import assess_product, prepare_trial, record_trial
from .adapters.easyeda import easyeda_check
from .adapters.kicad.read import native_check
from .agents import AGENTS, ALIASES
from .board import revise_board
from .checks import (
    check_connectivity,
    check_constraints,
    check_layout,
    get_design_rules,
    render_design,
    validate_contracts,
)
from .datasheets import fetch_datasheet, search_datasheets
from .easyeda_revision import revise_easyeda
from .extraction import extract_datasheet
from .integration import doctor, install_skills
from .modules import compose_drawing
from .production import manufacture, verify_release
from .project import (
    compare_design,
    generate,
    get_project_context,
    initialize,
    inspect_design,
    snapshot,
    sources,
)
from .report import review_report
from .simulation import simulate
from .sourcing import compare_parts, estimate_cost, refresh_prices
from .stencil import check_stencil

app = typer.Typer(
    help="Fabloom-Plus 硬件工程工作台",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)


def main() -> None:
    """统一 Windows 重定向输出的字符编码并启动命令行。"""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    if args == ["--version"]:
        typer.echo(__version__)
        return
    # 两个发行入口共用 init 语义。产品路径及产品选项仍交给原有初始化命令。
    if args[:1] == ["init"]:
        first = args[1].partition("=")[0] if len(args) > 1 else None
        if first is None or (
            first.startswith("-") and first not in {"--", "--name", "--full", "--no-full"}
        ):
            args[0] = "setup"
    if args[:1] in (["setup"], ["uninstall"]):
        # 简写统一转给同一个参数解析器，直接执行 Python 和使用 npm 时行为一致。
        for index, arg in enumerate(args):
            if arg == "--":
                break
            if arg.startswith("--") and (arg[2:] in AGENTS or arg[2:] in ALIASES):
                args[index] = f"--agent={arg[2:]}"
    app(args=args, prog_name="fabloom")


def command(name: str, function: Callable[..., dict], group: typer.Typer = app) -> None:
    """采用业务函数的签名注册命令并统一诊断输出。

    Args:
        name: 对外的命令名称。
        function: 返回结构化工程结果的共享函数。
        group: 挂载命令的分组，默认使用主命令行。
    """

    @wraps(function)
    def invoke(*args: Any, **kwargs: Any) -> None:
        """执行单次调用，区分校验失败与运行错误。

        Args:
            *args: 位置参数。
            **kwargs: Typer 解析的选项。

        Raises:
            typer.Exit: 校验失败返回 1，输入、环境或证据缺失返回 2。
        """
        try:
            result = function(*args, **kwargs)
        except ValidationError as exc:
            result = {
                "status": "error",
                "message": "输入数据校验失败",
                "issues": [
                    {
                        "field": error["loc"],
                        "type": error["type"],
                        "reason": str(error.get("ctx", {}).get("error", "字段类型或取值无效")),
                    }
                    for error in exc.errors()
                ],
            }
        except (ValueError, OSError, ParseError) as exc:
            result = {"status": "error", "message": f"操作失败，{exc}"}
        console = Console(highlight=False)
        if console.is_terminal:
            console.print_json(data=result, ensure_ascii=False)
        else:
            typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
        code = {"fail": 1, "missing": 2, "error": 2}.get(result.get("status", ""), 0)
        if code:
            raise typer.Exit(code)

    command_help = (function.__doc__ or "").splitlines()[0]
    group.command(name, help=command_help)(invoke)


def _interactive_terminal() -> bool:
    """判断当前终端是否支持交互式多选。

    Returns:
        输入和输出均连接到可交互终端时为真。
    """
    return sys.stdin.isatty() and sys.stdout.isatty() and os.getenv("TERM") != "dumb"


def setup_workspace(
    directory: workspace.Workspace = Path("."),
    agent: workspace.Agents = None,
    all_agents: workspace.All = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="预览所选客户端的变更。")] = False,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", "--no-interactive", help="跳过菜单，按自动检测结果安装。")
    ] = False,
) -> dict:
    """选择要安装的 Agent 并初始化工作区。创建产品请用 fabloom init <产品目录>。

    Args:
        directory: 目标工作区，默认当前目录。
        agent: 显式选择的客户端，跳过菜单。
        all_agents: 直接安装全部客户端。
        dry_run: 只预览变更。
        yes: 跳过菜单，沿用自动检测或指定的客户端。

    Returns:
        工作区安装结果或预览计划。

    Raises:
        typer.Exit: 取消选择返回 130，已安装全部客户端返回 0。
    """
    if not agent and not all_agents and not yes and _interactive_terminal():
        from .agent_menu import choose_agents

        root = directory.resolve()
        installed = workspace.installed_agents(root)
        if installed == AGENTS.keys():
            typer.echo("工作区已安装全部 Agent。")
            raise typer.Exit()
        agent = choose_agents(root, installed, dry_run)
        if not agent:
            typer.echo("已取消安装。", err=True)
            raise typer.Exit(130)
    return workspace.setup(directory, agent, all_agents, dry_run)


def erc(project: Path) -> dict:
    """运行原生电气规则检查。

    Args:
        project: 产品根目录。

    Returns:
        ERC 的错误、警告和原生定位信息。
    """
    sheet, _ = sources(project)
    if not sheet.is_file():
        return {"status": "missing", "reason": f"缺少 {sheet.name}"}
    return native_check(sheet)


def render(
    project: Path,
    side: Literal["schematic", "front", "back", "inner1", "inner2"] = "schematic",
    region: Annotated[
        list[float] | None,
        typer.Option(help="以毫米为单位依次传入左、上、宽、高，重复四次 --region。"),
    ] = None,
) -> dict:
    """导出原理图或指定板面的 SVG 与 PNG。

    Args:
        project: 产品根目录。
        side: 原理图、顶底面或四层板的 inner1、inner2。
        region: 可选的图幅相对毫米坐标和尺寸。

    Returns:
        渲染文件的绝对路径和复核状态。

    Raises:
        ValueError: 图面名称不受支持。
    """
    if side not in ("schematic", "front", "back", "inner1", "inner2"):
        raise ValueError("请选择 schematic、front、back、inner1 或 inner2。")
    return render_design(project, side, region or None)


skills = typer.Typer(no_args_is_help=True)
mcp = typer.Typer(no_args_is_help=True)
app.add_typer(skills, name="skills", help="检查工作区技能。")
app.add_typer(mcp, name="mcp", help="检查工作区 MCP 服务。")
command("list", workspace.skills_list, skills)
command("status", workspace.mcp_status, mcp)
command("agents", workspace.list_agents)
command("setup", setup_workspace)
command("update", workspace.update)
command("repair", workspace.repair)
command("uninstall", workspace.uninstall)
command("status", workspace.status)
command("init", initialize)
command("doctor", doctor)
command("install-skills", install_skills)
command("draw", generate)
command("compose", compose_drawing)
command("context", get_project_context)
command("inspect", inspect_design)
command("rules", get_design_rules)
command("validate", validate_contracts)
command("datasheet", search_datasheets)
command("extract-datasheet", extract_datasheet)
command("fetch-datasheet", fetch_datasheet)
command("constraints", check_constraints)
command("erc", erc)
command("connectivity", check_connectivity)
command("layout", check_layout)
command("revise-board", revise_board)
command("render", render)
command("snapshot", snapshot)
command("compare", compare_design)
command("cost", estimate_cost)
command("compare-parts", compare_parts)
command("refresh-prices", refresh_prices)
command("simulate", simulate)
command("manufacture", manufacture)
command("stencil", check_stencil)
command("verify-release", verify_release)
command("easyeda-check", easyeda_check)
command("revise-easyeda", revise_easyeda)
command("assess", assess_product)
command("report", review_report)
command("prepare-trial", prepare_trial)
command("record-trial", record_trial)


if __name__ == "__main__":
    main()
