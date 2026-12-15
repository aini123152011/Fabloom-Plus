"""在交互终端中选择要追加的 Agent，确认前只读取工作区信息。"""

from pathlib import Path

from prompt_toolkit.application import Application
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.layout import HSplit, Layout
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import CheckboxList, Label

from .agents import AGENTS, detect_agents


def choose_agents(root: Path, installed: set[str], dry_run: bool) -> list[str]:
    """显示可滚动的多选菜单，将本机检测到的可用客户端置顶并预选。

    Args:
        root: 目标工作区的绝对路径。
        installed: 已登记的客户端，本次只提供追加操作。
        dry_run: 为真时标明回车仅预览变更。

    Returns:
        用户确认的规范化标识列表，取消时返回空列表。
    """
    detected = set(detect_agents(root))
    available = [key for key in AGENTS if key not in installed]
    available.sort(key=lambda key: key not in detected)
    choices = []
    for key in available:
        agent = AGENTS[key]
        label = agent.name
        if key in detected:
            label += "  · 已检测"
        if not agent.config:
            label += "  · MCP 需手动导入"
        choices.append((key, label))
    menu = CheckboxList(
        choices, default_values=[key for key in available if key in detected], select_character="x"
    )
    keys = KeyBindings()

    @keys.add("a", eager=True)
    @keys.add("n", eager=True)
    def select_many(event: KeyPressEvent) -> None:
        """全选或清空当前可追加的客户端。

        Args:
            event: 用户按下的快捷键事件。
        """
        menu.current_values[:] = available if event.data == "a" else []

    @keys.add("enter", eager=True)
    def confirm(event: KeyPressEvent) -> None:
        """要求显式选择至少一项，避免空列表触发自动安装。

        Args:
            event: 回车事件。
        """
        if menu.current_values:
            event.app.exit(result=menu.current_values.copy())

    @keys.add("escape")
    @keys.add("c-c")
    @keys.add("c-d")
    def cancel(event: KeyPressEvent) -> None:
        """取消本次操作并恢复原终端。

        Args:
            event: 取消或结束输入事件。
        """
        event.app.exit(result=[])

    action = "预览" if dry_run else "安装"
    heading = "追加 Agent" if installed else "选择 Agent"
    title = Label(
        lambda: f"Fabloom-Plus  {heading}    已选 {len(menu.current_values)}/{len(available)}",
        style="bold",
    )
    footer = Label(
        lambda: (
            f"回车{action}  ·  Esc 取消"
            if menu.current_values
            else "请至少选择一个 Agent  ·  Esc 取消"
        )
    )
    body = HSplit(
        [
            title,
            Label(str(root)),
            Label("↑ ↓ 移动  ·  空格勾选  ·  a 全选  ·  n 清空"),
            menu,
            footer,
        ]
    )
    app = Application[list[str]](
        layout=Layout(body, focused_element=menu),
        key_bindings=keys,
        style=Style.from_dict(
            {"checkbox-checked": "ansigreen", "checkbox-selected": "bold reverse"}
        ),
        full_screen=True,
        erase_when_done=True,
    )
    try:
        return app.run()
    except (EOFError, KeyboardInterrupt):
        return []
