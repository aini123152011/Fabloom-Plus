"""Fabloom 命令行入口，输出 UTF-8 JSON 供终端和 AI 客户端读取。"""

import json
import os
import sys
from collections.abc import Callable
from functools import cache, wraps
from pathlib import Path
from typing import Annotated, Any
from xml.etree.ElementTree import ParseError

import typer
from pydantic import ValidationError
from rich.console import Console

from . import __version__, workspace
from .adapters import VisualSide
from .core.errors import InactiveModule, validation_error
from .workspace.agents import AGENTS, ALIASES
from .workspace.integration import doctor, install_skills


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
            first.startswith("-")
            and first not in {"--", "--name", "--eda", "--full", "--no-full", "--module", "--help"}
        ):
            args[0] = "setup"
    if args[:1] in (["setup"], ["uninstall"]):
        # 简写统一转给同一个参数解析器，直接执行 Python 和使用 npm 时行为一致。
        for index, arg in enumerate(args):
            if arg == "--":
                break
            if arg.startswith("--") and (arg[2:] in AGENTS or arg[2:] in ALIASES):
                args[index] = f"--agent={arg[2:]}"
    workspace_only = bool(args) and (args[0] == "skills" or args[0] in _WORKSPACE_COMMANDS)
    _application(workspace_only)(args=args, prog_name="fabloom")


def command(
    group: typer.Typer,
    name: str,
    function: Callable[..., dict],
    *,
    panel: str | None = None,
    hidden: bool = False,
) -> None:
    """采用业务函数的签名注册命令并统一诊断输出。

    Args:
        group: 挂载命令的分组。
        name: 对外的命令名称。
        function: 返回结构化工程结果的共享函数。
        panel: 帮助信息中的分组面板名称。
        hidden: 是否在主帮助列表中隐藏旧版兼容命令。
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
        except InactiveModule as exc:
            result = {"status": "missing", "reason": str(exc), "skills": [], "checks": {}}
        except ValidationError as exc:
            result = validation_error(exc)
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
    group.command(name, help=command_help, rich_help_panel=panel, hidden=hidden)(invoke)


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
        from .workspace.agent_menu import choose_agents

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


def render(
    project: Path,
    side: VisualSide = "schematic",
    region: Annotated[
        list[float] | None,
        typer.Option(help="以毫米为单位依次传入左、上、宽、高，重复四次 --region。"),
    ] = None,
    zones: Annotated[
        bool,
        typer.Option("--zones", help="对原理图按已绘制的分区框自动裁剪局部高清图。"),
    ] = False,
    confirm_export: Annotated[
        bool, typer.Option("--confirm-export", help="登记已核实来自当前版本的 audit/<图面>.png。")
    ] = False,
) -> dict:
    """导出原理图或指定板面的 SVG 与 PNG，支持按原理图分区自动裁图。

    Args:
        project: 产品根目录。
        side: 原理图、顶底面或四层板的 inner1、inner2。
        region: 可选的图幅相对毫米坐标和尺寸。
        zones: 为真时对原理图按分区框逐块裁剪高清 PNG。
        confirm_export: 确认手工整图与当前原生设计或制造包对应。

    Returns:
        渲染文件的绝对路径和复核状态。

    Raises:
        ValueError: 图面名称不受支持。
    """
    from .verification.visuals import render_design

    return render_design(project, side, region or None, zones=zones, confirm_export=confirm_export)


_WORKSPACE_COMMANDS: dict[str, Callable[..., dict]] = {
    "agents": workspace.list_agents,
    "setup": setup_workspace,
    "update": workspace.update,
    "repair": workspace.repair,
    "uninstall": workspace.uninstall,
    "status": workspace.status,
    "doctor": doctor,
    "install-skills": install_skills,
}


@cache
def _application(workspace_only: bool) -> typer.Typer:
    """构建独立的工作区入口或完整命令树。

    Args:
        workspace_only: 安装、维护和诊断时仅加载工作区依赖。

    Returns:
        可重复调用的命令行应用，主帮助始终使用完整命令树。
    """
    app = typer.Typer(
        help="Fabloom-Plus 硬件工程工作台",
        no_args_is_help=True,
        add_completion=False,
        pretty_exceptions_enable=False,
    )
    skills = typer.Typer(no_args_is_help=True)
    app.add_typer(skills, name="skills", help="检查工作区技能。", rich_help_panel="工作区与客户端")
    command(skills, "list", workspace.skills_list)
    for name, function in _WORKSPACE_COMMANDS.items():
        command(app, name, function, panel="工作区与客户端", hidden=name == "install-skills")
    if not workspace_only:
        _register_project_commands(app)
    return app


def __getattr__(name: str) -> typer.Typer:
    """在 Python 调用方显式导入 app 时提供完整命令行。

    Args:
        name: 模块属性名。

    Returns:
        含工作区和产品命令的应用。

    Raises:
        AttributeError: 请求的属性不存在。
    """
    if name == "app":
        return _application(False)
    raise AttributeError(name)


def _register_project_commands(app: typer.Typer) -> None:
    """按需加载工程命令及其 EDA、几何、手册和制造依赖。

    Args:
        app: 已包含工作区命令的完整应用。
    """
    from .acceptance import assess_product, prepare_trial, record_trial
    from .adapters.easyeda import easyeda_check
    from .design.board import revise_board
    from .design.brainstorm import brainstorm, feasibility
    from .design.continuation import continue_project, impact
    from .design.drafting import draft_contracts
    from .design.easyeda_revision import revise_easyeda, run_easyeda
    from .design.generate import generate
    from .design.knowledge import design_rules, list_lessons, retire_advice
    from .design.lessons import capture_lesson, promote_lesson, verify_lesson
    from .design.library import list_modules, publish_module
    from .design.modules import compose_drawing
    from .design.stage_check import stage_check
    from .design.stages import list_delivery_modules, stage_context
    from .engineering.simulation import simulate
    from .manufacturing import manufacture, verify_release
    from .manufacturing.stencil import check_stencil
    from .project import compare_design, initialize, inspect_design, snapshot
    from .project.scope import disable_modules, enable_modules
    from .project.tasks import create_task, list_tasks, update_task
    from .reporting.report import review_report
    from .sourcing import compare_parts, estimate_cost, optimize_cost, refresh_prices
    from .sourcing.cache import price
    from .sourcing.datasheets import fetch_datasheet, search_datasheets
    from .sourcing.extraction import extract_datasheet
    from .sourcing.providers import pcb_price
    from .verification import (
        check_connectivity,
        check_constraints,
        check_layout,
        check_schematic_layout,
        erc,
        validate_contracts,
    )

    tasks = typer.Typer(no_args_is_help=True)
    app.add_typer(
        tasks, name="task", help="管理工程任务、依赖和验证证据。", rich_help_panel="方案与任务"
    )
    command(tasks, "create", create_task)
    command(tasks, "update", update_task)
    command(tasks, "list", list_tasks)
    command(app, "brainstorm", brainstorm, panel="方案与任务")
    command(app, "feasibility", feasibility, panel="方案与任务")
    command(app, "continue", continue_project, panel="方案与任务")
    command(app, "impact", impact, panel="方案与任务")
    command(app, "stage-check", stage_check, panel="方案与任务")

    lessons = typer.Typer(no_args_is_help=True)
    app.add_typer(
        lessons,
        name="lesson",
        help="采集问题、复验修正和维护工作区经验。",
        rich_help_panel="方案与任务",
    )
    command(lessons, "capture", capture_lesson)
    command(lessons, "list", list_lessons)
    command(lessons, "verify", verify_lesson)
    command(lessons, "promote", promote_lesson)
    command(lessons, "retire", retire_advice)

    modules = typer.Typer(no_args_is_help=True)
    app.add_typer(
        modules, name="module", help="发布与检索工作区电路模块。", rich_help_panel="方案与任务"
    )
    command(modules, "publish", publish_module)
    command(modules, "list", list_modules)

    delivery = typer.Typer(no_args_is_help=True)
    app.add_typer(
        delivery, name="modules", help="管理产品的交付范围。", rich_help_panel="方案与任务"
    )
    command(delivery, "list", list_delivery_modules)
    command(delivery, "enable", enable_modules)
    command(delivery, "disable", disable_modules)

    # 工程初始化、原理图与契约
    command(app, "init", initialize, panel="工程与原理图")
    command(app, "easyeda-run", run_easyeda, panel="工程与原理图")
    command(app, "context", stage_context, panel="工程与原理图")
    command(app, "rules", design_rules, panel="工程与原理图")
    command(app, "compose", compose_drawing, panel="工程与原理图")
    command(app, "draw", generate, panel="工程与原理图")
    command(app, "inspect", inspect_design, panel="工程与原理图")
    command(app, "erc", erc, panel="工程与原理图")
    command(app, "schematic-layout", check_schematic_layout, panel="工程与原理图")
    command(app, "validate", validate_contracts, panel="工程与原理图")
    command(app, "constraints", check_constraints, panel="工程与原理图")
    command(app, "draft-contracts", draft_contracts, panel="工程与原理图")
    command(app, "snapshot", snapshot, panel="工程与原理图")
    command(app, "compare", compare_design, panel="工程与原理图")

    # 原厂手册与器件选型
    command(app, "fetch-datasheet", fetch_datasheet, panel="手册与选型")
    command(app, "datasheet", search_datasheets, panel="手册与选型")
    command(app, "extract-datasheet", extract_datasheet, panel="手册与选型")
    command(app, "refresh-prices", refresh_prices, panel="手册与选型")
    command(app, "price", price, panel="手册与选型")
    command(app, "pcb-price", pcb_price, panel="手册与选型")
    command(app, "cost", estimate_cost, panel="手册与选型")
    command(app, "optimize-cost", optimize_cost, panel="手册与选型")
    command(app, "compare-parts", compare_parts, panel="手册与选型")

    # PCB 布局、改版、仿真与导图
    command(app, "connectivity", check_connectivity, panel="PCB 与仿真")
    command(app, "layout", check_layout, panel="PCB 与仿真")
    command(app, "revise-board", revise_board, panel="PCB 与仿真")
    command(app, "render", render, panel="PCB 与仿真")
    command(app, "simulate", simulate, panel="PCB 与仿真")
    command(app, "easyeda-check", easyeda_check, panel="PCB 与仿真")
    command(app, "revise-easyeda", revise_easyeda, panel="PCB 与仿真")

    # 制造交付与实物验收
    command(app, "manufacture", manufacture, panel="制造与验收")
    command(app, "stencil", check_stencil, panel="制造与验收")
    command(app, "verify-release", verify_release, panel="制造与验收")
    command(app, "assess", assess_product, panel="制造与验收")
    command(app, "report", review_report, panel="制造与验收")
    command(app, "prepare-trial", prepare_trial, panel="制造与验收")
    command(app, "record-trial", record_trial, panel="制造与验收")


if __name__ == "__main__":
    main()
