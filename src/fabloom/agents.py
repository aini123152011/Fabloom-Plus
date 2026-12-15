"""定义各 Agent 的工作区技能入口、MCP 配置路径和本地服务格式。"""

import json
import re
import shutil
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.exceptions import TOMLKitError


@dataclass(frozen=True)
class Agent:
    """一种客户端的工程级接入约定。

    Attributes:
        name: 客户端显示名。
        config: 工程内直接读取的配置路径，空值表示导出供手动导入的片段。
        skills: 该客户端可发现的项目技能目录。
        schema: 服务对象的字段约定，默认采用通用 mcpServers。
        executable: 自动检测时查询的本地命令名。
    """

    name: str
    config: str = ""
    skills: str = ".agents/skills"
    schema: str = "standard"
    executable: str = ""


AGENTS = {
    "codex": Agent("Codex", ".codex/config.toml", schema="codex", executable="codex"),
    "claude-code": Agent("Claude Code", ".mcp.json", ".claude/skills", executable="claude"),
    "cursor": Agent("Cursor", ".cursor/mcp.json", executable="cursor"),
    "gemini-cli": Agent("Gemini CLI", ".gemini/settings.json", executable="gemini"),
    "github-copilot": Agent(
        "VS Code / GitHub Copilot", ".vscode/mcp.json", schema="vscode", executable="code"
    ),
    "opencode": Agent("OpenCode", "opencode.json", schema="opencode", executable="opencode"),
    "qwen-code": Agent("Qwen Code", ".qwen/settings.json", ".qwen/skills", executable="qwen"),
    "roo": Agent("Roo Code", ".roo/mcp.json", ".roo/skills"),
    "kiro-cli": Agent("Kiro", ".kiro/settings/mcp.json", ".kiro/skills", executable="kiro-cli"),
    "antigravity": Agent("Antigravity", ".agents/mcp_config.json", executable="agy"),
    "devin": Agent(
        "Devin for Terminal", ".devin/mcp_config.json", ".devin/skills", executable="devin"
    ),
    "droid": Agent("Factory Droid", ".factory/mcp.json", schema="stdio", executable="droid"),
    # Copilot CLI 在 Git 仓库内优先读取 Claude Code 也能识别的项目配置。
    "copilot-cli": Agent("GitHub Copilot CLI", ".mcp.json", executable="copilot"),
    "kilo": Agent("Kilo Code", "kilo.json", schema="kilo", executable="kilo"),
    "windsurf": Agent("Windsurf", skills=".windsurf/skills", executable="windsurf"),
    "cline": Agent("Cline", executable="cline"),
    "trae": Agent("Trae", skills=".trae/skills", executable="trae"),
    "trae-cn": Agent("Trae CN", skills=".trae/skills"),
    "kimi-code-cli": Agent("Kimi Code CLI", executable="kimi"),
    "qoder": Agent("Qoder", skills=".qoder/skills", executable="qodercli"),
    "codebuddy": Agent("CodeBuddy", skills=".codebuddy/skills", executable="codebuddy"),
    "lingma": Agent("通义灵码", skills=".lingma/skills", executable="lingma"),
    "augment": Agent("Augment Code", skills=".augment/skills", executable="auggie"),
    "amp": Agent("Amp", schema="amp", executable="amp"),
    "continue": Agent("Continue", skills=".continue/skills", executable="cn"),
    "zcode": Agent(
        "ZCode", ".zcode/config.json", ".zcode/skills", schema="zcode", executable="zcode"
    ),
    "zed": Agent("Zed", schema="zed", executable="zed"),
    "universal": Agent("通用 Agent Skills 与 stdio MCP"),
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
MCP_ARGS = ["-I", "-m", "fabloom.mcp"]
ZCODE_CONFIGS = (".zcode/config.json", "zcode.json", ".agents/mcp.json")


def detect_agents(root: Path) -> list[str]:
    """通过命令或已有的专属配置识别客户端，共用技能目录不参与推断。

    Args:
        root: 目标工程目录。

    Returns:
        本机可检测的客户端标识。
    """
    found = []
    for key, agent in AGENTS.items():
        command = agent.executable and shutil.which(agent.executable)
        config = agent.config and (root / config_path(root, key)).is_file()
        # ZCode 桌面版可独立安装，命令行程序未必会加入 PATH。
        desktop = key == "zcode" and (Path.home() / ".zcode/cli/config.json").is_file()
        # 同名目录无法区分地区版，已有 .mcp.json 也无法判断用户是否安装 Copilot。
        private = (
            agent.skills != ".agents/skills"
            and key != "trae-cn"
            and (root / agent.skills).parent.is_dir()
        )
        if command or desktop or (config and key != "copilot-cli") or private:
            found.append(key)
    return found


def config_path(root: Path, key: str) -> str:
    """优先沿用已有的 OpenCode、Kilo JSONC 和客户端原生位置。

    Args:
        root: 目标工程目录。
        key: 规范化的客户端标识。

    Returns:
        相对工作区的配置或导入片段路径。
    """
    if key in ("opencode", "kilo") and (root / f"{key}.jsonc").is_file():
        return f"{key}.jsonc"
    if (
        key == "zcode"
        and (root / "zcode.json").is_file()
        and not (root / AGENTS[key].config).is_file()
    ):
        return "zcode.json"
    return AGENTS[key].config or f".fabloom/import/{key}.json"


def server_entry(schema: str, document: dict) -> tuple[tuple[str, ...], dict]:
    """按客户端约定生成 stdio 端点，直接使用已安装的解释器。

    Args:
        schema: Agent 声明的配置类型。
        document: 当前配置，用于判断 OpenCode 旧版字段。

    Returns:
        服务集合的逐层键名与单个服务的启动参数。
    """
    entry: dict[str, Any] = {"command": sys.executable, "args": MCP_ARGS}
    if schema == "codex":
        return ("mcp_servers",), {**entry, "startup_timeout_sec": 30}
    if schema == "vscode":
        return ("servers",), {"type": "stdio", **entry}
    if schema == "zcode":
        return ("mcp", "servers"), {"type": "stdio", **entry}
    if schema in ("opencode", "kilo"):
        mcp = document.get("mcp", {})
        legacy = (
            isinstance(mcp, dict)
            and bool(mcp.keys() - {"servers", "timeout"})
            and "servers" not in mcp
        )
        keys = ("mcp",) if legacy or schema == "kilo" else ("mcp", "servers")
        return keys, {"type": "local", "command": [sys.executable, *MCP_ARGS]}
    if schema == "zed":
        return ("context_servers",), {**entry, "env": {}}
    if schema == "amp":
        return ("amp.mcpServers",), entry
    if schema == "stdio":
        entry["type"] = "stdio"
    return ("mcpServers",), entry


# 屏蔽注释时保留字符偏移，后续只替换目标值，避免重排用户的 JSONC 文档。
_STRING = r'"(?:[^"\\]|\\.)*"'
_JSONC = re.compile(_STRING + r"|//[^\r\n]*|/\*.*?\*/", re.S)
_TRAILING = re.compile(_STRING + r"|,(?=\s*[}\]])")


def _object(pairs: list[tuple[str, Any]]) -> dict:
    """拒绝解析结果依赖读取顺序的重复配置键。

    Args:
        pairs: 原始对象中的全部键值对。

    Returns:
        唯一键组成的对象。

    Raises:
        ValueError: 出现重复键。
    """
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("客户端配置含重复键。")
    return result


def _members(text: str, start: int) -> Iterator[tuple[str, int, int, int]]:
    """用标准解码器跳过完整的嵌套值并定位每个成员。

    Args:
        text: 已屏蔽注释和尾逗号的合法 JSON。
        start: 当前对象左大括号的偏移。

    Yields:
        键名、键起点、值起点与值结束位置。
    """
    decoder = json.JSONDecoder()
    index = start + 1
    while True:
        index = len(text) - len(text[index:].lstrip())
        if text[index] == "}":
            return
        key, end = decoder.raw_decode(text, index)
        value = text.index(":", end) + 1
        value = len(text) - len(text[value:].lstrip())
        _, end = decoder.raw_decode(text, value)
        yield key, index, value, end
        index = len(text) - len(text[end:].lstrip())
        if text[index] == "}":
            return
        index += 1


class Config:
    """可局部编辑的客户端配置，保留手写注释和其他服务。

    Attributes:
        entry: 当前 Fabloom 服务节点，缺失时为 None。
        target: 此版本所需的服务节点。
        depth: 安装时已存在的父级数量，用于卸载时保留原有对象。
    """

    def __init__(self, raw: bytes | None, schema: str) -> None:
        """读取 TOML 或带注释的 JSON 并确定服务节点位置。

        Args:
            raw: 配置原始字节，缺失文件传入 None。
            schema: 客户端的服务约定。

        Raises:
            ValueError: 配置损坏或服务容器类型不合法。
        """
        self.toml = schema == "codex"
        self.bom = b"\xef\xbb\xbf" if raw and raw.startswith(b"\xef\xbb\xbf") else b""
        self.text = raw.decode("utf-8-sig") if raw is not None else ("" if self.toml else "{}\n")
        self.document: Any
        try:
            if self.toml:
                self.document = tomlkit.parse(self.text)
            else:
                self.uncommented = _JSONC.sub(
                    lambda m: m[0] if m[0].startswith('"') else " " * len(m[0]), self.text
                )
                # 两次扫描都跳过字符串，避免改掉命令行参数、URL 或文本里的逗号。
                self.masked = _TRAILING.sub(
                    lambda m: " " if m[0] == "," else m[0], self.uncommented
                )
                self.document = json.loads(self.masked, object_pairs_hook=_object)
        except (TOMLKitError, json.JSONDecodeError) as exc:
            raise ValueError("客户端配置语法错误。") from exc
        if not isinstance(self.document, dict):
            raise ValueError("客户端配置根节点必须为对象。")
        self.keys, self.target = server_entry(schema, self.document)
        obj = self.document
        self.depth = 0
        for key in self.keys:
            if key not in obj:
                break
            obj = obj[key]
            if not isinstance(obj, dict):
                raise ValueError(f"配置节点 {key} 必须为对象。")
            self.depth += 1
        self.entry = obj.get("fabloom") if self.depth == len(self.keys) else None
        if self.depth == len(self.keys) and "fabloom" in obj and not isinstance(self.entry, dict):
            raise ValueError("已有 fabloom 服务格式无效。")

    def render(self, remove: bool, original_depth: int) -> bytes:
        """只修改 Fabloom 服务及其独占容器，保留原有同级字段。

        Args:
            remove: 是否移除本工具安装的服务。
            original_depth: 安装前存在的父节点数量。

        Returns:
            供事务写入的 UTF-8 配置。
        """
        if self.toml:
            if remove:
                del self.document["mcp_servers"]["fabloom"]
                if not original_depth and not self.document["mcp_servers"]:
                    del self.document["mcp_servers"]
            else:
                if "mcp_servers" not in self.document:
                    self.document["mcp_servers"] = tomlkit.table()
                self.document["mcp_servers"]["fabloom"] = self.target
            return self.bom + tomlkit.dumps(self.document).encode()
        path = [*self.keys, "fabloom"]
        start = self.masked.index("{")
        obj = self.document
        for level, key in enumerate(path):
            fields = list(_members(self.masked, start))
            offsets = {name: (pos, value, end) for name, pos, value, end in fields}
            if key not in offsets:
                payload = self.target
                for nested in reversed(path[level + 1 :]):
                    payload = {nested: payload}
                item = json.dumps(key) + ": " + json.dumps(payload, ensure_ascii=False)
                suffix = "," if fields else ""
                content = self.text[: start + 1] + item + suffix + self.text[start + 1 :]
                break
            pos, value, end = offsets[key]
            if remove and level >= original_depth and level < len(self.keys):
                child = obj[key]
                if len(child) == 1 and (
                    level + 1 == len(self.keys) or len(child[path[level + 1]]) == 1
                ):
                    # 父节点只有本工具生成的服务链时一起清理。
                    key = path[-1]
            if key == "fabloom":
                if remove:
                    left = self.masked[:pos].rstrip()
                    # 尾逗号只在解析视图中屏蔽，移除字段时保留相邻注释。
                    right = self.uncommented[end:].lstrip()
                    prefix, suffix = self.text[:pos], self.text[end:]
                    if right.startswith(","):
                        comma = len(suffix) - len(right)
                        suffix = suffix[:comma] + suffix[comma + 1 :]
                    elif left.endswith(","):
                        prefix = prefix[: len(left) - 1] + prefix[len(left) :]
                    content = prefix + suffix
                else:
                    content = (
                        self.text[:value]
                        + json.dumps(self.target, ensure_ascii=False)
                        + self.text[end:]
                    )
                break
            start, obj = value, obj[key]
        return self.bom + content.encode()
