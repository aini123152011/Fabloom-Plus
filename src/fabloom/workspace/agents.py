"""定义各 Agent 的工作区技能位置和客户端发现规则。"""

import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Agent:
    """一种客户端的工程级接入约定。

    Attributes:
        name: 客户端显示名。
        skills: 该客户端可发现的项目技能目录。
        executable: 自动检测时查询的本地命令名。
    """

    name: str
    skills: str = ".agents/skills"
    executable: str = ""


AGENTS = {
    "codex": Agent("Codex", executable="codex"),
    "claude-code": Agent("Claude Code", skills=".claude/skills", executable="claude"),
    "cursor": Agent("Cursor", executable="cursor"),
    "gemini-cli": Agent("Gemini CLI", executable="gemini"),
    "github-copilot": Agent("VS Code / GitHub Copilot", executable="code"),
    "opencode": Agent("OpenCode", executable="opencode"),
    "qwen-code": Agent("Qwen Code", skills=".qwen/skills", executable="qwen"),
    "roo": Agent("Roo Code", skills=".roo/skills"),
    "kiro-cli": Agent("Kiro", skills=".kiro/skills", executable="kiro-cli"),
    "antigravity": Agent("Antigravity", executable="agy"),
    "devin": Agent("Devin for Terminal", skills=".devin/skills", executable="devin"),
    "droid": Agent("Factory Droid", executable="droid"),
    "copilot-cli": Agent("GitHub Copilot CLI", executable="copilot"),
    "kilo": Agent("Kilo Code", executable="kilo"),
    "windsurf": Agent("Windsurf", skills=".windsurf/skills", executable="windsurf"),
    "cline": Agent("Cline", executable="cline"),
    "trae": Agent("Trae", skills=".trae/skills", executable="trae"),
    "trae-cn": Agent("Trae CN", skills=".trae/skills"),
    "kimi-code-cli": Agent("Kimi Code CLI", executable="kimi"),
    "qoder": Agent("Qoder", skills=".qoder/skills", executable="qodercli"),
    "codebuddy": Agent("CodeBuddy", skills=".codebuddy/skills", executable="codebuddy"),
    "lingma": Agent("通义灵码", skills=".lingma/skills", executable="lingma"),
    "augment": Agent("Augment Code", skills=".augment/skills", executable="auggie"),
    "amp": Agent("Amp", executable="amp"),
    "continue": Agent("Continue", skills=".continue/skills", executable="cn"),
    "zcode": Agent("ZCode", skills=".zcode/skills", executable="zcode"),
    "zed": Agent("Zed", executable="zed"),
    "universal": Agent("通用 Agent Skills"),
}
ALIASES = {
    "claude": "claude-code",
    "gemini": "gemini-cli",
    "copilot": "github-copilot",
    "vscode": "github-copilot",
    "qwen": "qwen-code",
    "kiro": "kiro-cli",
    "roo-code": "roo",
    "kimi": "kimi-code-cli",
    "kilo-code": "kilo",
    "antigravity-cli": "antigravity",
    "code": "github-copilot",
    "github-copilot-cli": "copilot-cli",
    "factory": "droid",
    "qoder-cn": "qoder",
    "auggie": "augment",
}
# 使用共享技能目录的客户端可通过各自独有的工作区标记识别。
WORKSPACE_MARKERS = {
    "codex": (".codex/config.toml",),
    "cursor": (".cursor",),
    "gemini-cli": (".gemini/settings.json",),
    "github-copilot": (".vscode",),
    "opencode": ("opencode.json", "opencode.jsonc"),
    "droid": (".factory",),
    "kilo": ("kilo.json", "kilo.jsonc"),
    "zcode": ("zcode.json",),
}


def detect_agents(root: Path) -> list[str]:
    """按命令、客户端专属目录或工作区标记识别客户端。

    Args:
        root: 目标工程目录，可以尚未创建。

    Returns:
        按登记顺序排列的客户端标识，共享技能目录不参与推断。
    """
    found = []
    for key, agent in AGENTS.items():
        command = agent.executable and shutil.which(agent.executable)
        marker = any((root / name).exists() for name in WORKSPACE_MARKERS.get(key, ()))
        # ZCode 桌面版可独立安装，命令行程序未必会加入 PATH。
        desktop = key == "zcode" and (Path.home() / ".zcode/cli/config.json").is_file()
        # Trae 两个版本共用目录，仅凭目录时只预选一个入口。
        private = (
            agent.skills != ".agents/skills"
            and key != "trae-cn"
            and (root / agent.skills).parent.is_dir()
        )
        if command or desktop or marker or private:
            found.append(key)
    return found
