"""验证多客户端安装、共享文件归属和升级事务。"""

import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from typer.testing import CliRunner

from fabloom import agent_menu, agents, cli, workspace
from fabloom.agents import AGENTS, MCP_ARGS, Config
from fabloom.cli import app


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """为文件操作测试提供独立目录，协议握手由全量安装用例实测。

    Args:
        tmp_path: 临时工作区。
        monkeypatch: 隔离测试用的服务探针。

    Returns:
        含中文和空格的工作区绝对路径。
    """
    monkeypatch.setattr(workspace, "probe_core", AsyncMock(return_value={"status": "pass"}))
    return tmp_path / "多客户端 验证"


def test_all_agents(tmp_path: Path) -> None:
    """通过命令行安装所有客户端并验证真实 stdio 通信和各自的服务格式。

    Args:
        tmp_path: 全量安装工作区。
    """
    runner = CliRunner()
    installed = runner.invoke(app, ["setup", str(tmp_path), "--all"])
    assert installed.exit_code == 0, installed.output
    report = json.loads(installed.stdout)
    assert report["mcp"] == {"status": "pass", "server": "fabloom", "tools": 24}
    assert set(report["agents"]) == set(AGENTS)
    assert set(report["imports"]) == {key for key, value in AGENTS.items() if not value.config}
    for key, client in AGENTS.items():
        destination = tmp_path / report["agents"][key]
        assert len(list((tmp_path / client.skills).glob("fabloom-*/SKILL.md"))) == 13
        assert (tmp_path / client.skills / "fabloom-pcb/references/power.md").is_file()
        parsed = Config(destination.read_bytes(), client.schema)
        assert parsed.entry == parsed.target
        if key in ("opencode", "kilo"):
            assert parsed.entry["command"] == [sys.executable, *MCP_ARGS]
        else:
            assert parsed.entry["command"] == sys.executable
            assert parsed.entry["args"] == MCP_ARGS
    assert (
        json.loads((tmp_path / "opencode.json").read_bytes())["mcp"]["servers"]["fabloom"]["type"]
        == "local"
    )
    assert json.loads((tmp_path / "kilo.json").read_bytes())["mcp"]["fabloom"]["type"] == "local"
    assert (
        json.loads((tmp_path / ".vscode/mcp.json").read_bytes())["servers"]["fabloom"]["type"]
        == "stdio"
    )
    assert len(list((tmp_path / ".fabloom/examples").rglob("*.*"))) == 16
    assert (tmp_path / ".fabloom/examples/constraints/simulation/transient.cir").is_file()
    assert (tmp_path / ".fabloom/knowledge/lessons/via-and-plane.md").is_file()
    assert not workspace.setup(tmp_path, all_agents=True, dry_run=True)["changes"]
    assert workspace.status(tmp_path)["status"] == "pass"
    assert workspace.uninstall(tmp_path)["status"] == "pass"
    assert not any(path.is_file() for path in tmp_path.rglob("*"))


@pytest.mark.parametrize(
    "keys,expected",
    [
        ("\r", {"zcode", "cursor"}),
        ("\x1b[B \x1b[B \r", {"cursor", "codex"}),
        ("n\r\x1b[B \x1b[A \r", {"cursor", "zcode"}),
        ("a\r", set(AGENTS) - {"claude-code"}),
        ("\x03", set()),
        ("\x1b", set()),
    ],
)
def test_agent_menu(
    root: Path, monkeypatch: pytest.MonkeyPatch, keys: str, expected: set[str]
) -> None:
    """向真实菜单发送按键，验证预选、移动、多选、空选保护与取消。

    Args:
        root: 尚未创建的工作区。
        monkeypatch: 固定本机检测结果。
        keys: 模拟终端的输入序列。
        expected: 确认追加的客户端集合。
    """
    monkeypatch.setattr(
        agent_menu, "detect_agents", lambda directory: ["cursor", "zcode", "claude-code"]
    )
    with create_pipe_input() as keyboard, create_app_session(input=keyboard, output=DummyOutput()):
        # 最后的中断键负责终止回车绑定失效时的等待，避免测试挂起。
        keyboard.send_text(keys if keys == "\x1b" else keys + "\x03")
        assert set(agent_menu.choose_agents(root, {"claude-code"}, False)) == expected
    assert not root.exists()


def test_menu_entry(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """验证交互入口、取消零写入、安装预览和脚本模式。

    Args:
        root: 临时工作区。
        monkeypatch: 模拟终端和返回的勾选结果。
    """
    runner = CliRunner()
    args = ["setup", str(root)]
    monkeypatch.setattr(cli, "_interactive_terminal", lambda: True)
    monkeypatch.setattr(agent_menu, "choose_agents", lambda *args: [])
    assert runner.invoke(app, args).exit_code == 130
    assert not root.exists()
    for options in (["--agent", "zcode"], ["--all"], ["--yes"], ["-y"], ["--no-interactive"]):
        result = runner.invoke(app, [*args, *options, "--dry-run"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["dry_run"]
    monkeypatch.setattr(agent_menu, "choose_agents", lambda *args: ["zcode", "cursor"])
    preview = runner.invoke(app, [*args, "--dry-run"])
    assert set(json.loads(preview.stdout)["agents"]) == {"zcode", "cursor"}
    assert not root.exists()
    assert runner.invoke(app, args).exit_code == 0
    assert workspace.installed_agents(root) == {"zcode", "cursor"}
    monkeypatch.setattr(agent_menu, "choose_agents", lambda *args: ["claude-code"])
    assert runner.invoke(app, args).exit_code == 0
    assert workspace.installed_agents(root) == {"claude-code", "cursor", "zcode"}


def test_selection(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """验证自动发现、别名去重、参数校验和预览的零写入。

    Args:
        root: 空工作区。
        monkeypatch: 屏蔽宿主机的客户端。
    """
    monkeypatch.setattr(agents.shutil, "which", lambda name: None)
    monkeypatch.setattr(Path, "home", lambda: root.parent / "user")
    assert workspace.setup(root, dry_run=True)["agents"] == {
        "universal": ".fabloom/import/universal.json"
    }
    assert not root.exists()
    with pytest.raises(ValueError, match="未知客户端"):
        workspace.setup(root, ["invalid"])
    with pytest.raises(ValueError, match="只能选择"):
        workspace.setup(root, ["codex"], True)
    assert not root.exists()
    (root / ".claude").mkdir(parents=True)
    (root / "opencode.jsonc").write_text('{"mcp":{"other":{"command":["old"]}}}', encoding="utf8")
    result = workspace.setup(root)
    assert result["agents"] == {"claude-code": ".mcp.json", "opencode": "opencode.jsonc"}
    assert "fabloom" in json.loads((root / "opencode.jsonc").read_bytes())["mcp"]
    assert not workspace.setup(root, ["claude,opencode", "claude-code"])["changes"]


@pytest.mark.parametrize("name", [".zcode/config.json", "zcode.json", ".agents/mcp.json"])
def test_zcode_workspace(root: Path, name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """验证 ZCode 原生与兼容入口、桌面检测、服务合并及卸载。

    Args:
        root: 隔离的测试工程。
        name: 已有服务所在的配置文件。
        monkeypatch: 隔离本机命令和客户端设置目录。
    """
    monkeypatch.setattr(agents.shutil, "which", lambda executable: None)
    monkeypatch.setattr(Path, "home", lambda: root.parent / "user")
    desktop = Path.home() / ".zcode/cli/config.json"
    desktop.parent.mkdir(parents=True)
    desktop.write_bytes(b"{}")
    assert agents.detect_agents(root) == ["zcode"]
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    fallback = name == ".agents/mcp.json"
    servers = {"existing": {"type": "stdio", "command": "other"}}
    original = json.dumps(
        {"mcpServers": servers} if fallback else {"mcp": {"servers": servers}}
    ).encode()
    path.write_bytes(original)
    if fallback:
        (root / ".zcode").mkdir()
        (root / ".zcode/config.json").write_bytes(b'{"mcp":{"servers":{}}}')
    assert workspace.list_agents(root)["agents"]["zcode"]["config"] == name
    assert workspace.setup(root, ["zcode"])["agents"] == {"zcode": name}
    doc = json.loads(path.read_bytes())
    installed = doc["mcpServers"] if fallback else doc["mcp"]["servers"]
    assert installed == servers | {
        "fabloom": {"type": "stdio", "command": sys.executable, "args": MCP_ARGS}
    }
    assert len(list((root / ".zcode/skills").glob("fabloom-*/SKILL.md"))) == 13
    assert not workspace.update(root)["changes"]
    if fallback:
        native = root / ".zcode/config.json"
        native.write_bytes(b'{"mcp":{"servers":{"other":{"type":"stdio","command":"old"}}}}')
        assert workspace.status(root)["conflicts"] == [".zcode/config.json"]
        assert workspace.repair(root)["status"] == "fail"
        assert json.loads(path.read_bytes())["mcpServers"] == installed
    assert workspace.uninstall(root, ["zcode"])["status"] == "pass"
    assert path.read_bytes() == original
    assert desktop.read_bytes() == b"{}"


def test_shared_resources(root: Path) -> None:
    """分端卸载时保护共享的技能目录、MCP 文件和产品资料。

    Args:
        root: 隔离目录。
    """
    workspace.setup(root, ["claude", "copilot-cli,cursor,trae,trae-cn"])
    shared = root / ".agents/skills/fabloom-design/SKILL.md"
    product = root / "product.json"
    product.write_bytes(b"{}")
    workspace.uninstall(root, ["claude", "trae", "cursor"])
    assert (root / ".mcp.json").exists() and shared.exists()
    assert (root / ".trae/skills/fabloom-design/SKILL.md").exists()
    assert not (root / ".claude/skills/fabloom-design/SKILL.md").exists()
    workspace.uninstall(root)
    assert not (root / ".mcp.json").exists() and not shared.exists()
    assert product.read_bytes() == b"{}"


def test_development_config(root: Path) -> None:
    """开发仓库使用已有的 uv 启动配置，安装和卸载保留原文。

    Args:
        root: 具备源码仓库结构的测试工作区。
    """
    (root / "src/fabloom").mkdir(parents=True)
    (root / "src/fabloom/mcp.py").touch()
    (root / "uv.lock").touch()
    config = root / ".codex/config.toml"
    config.parent.mkdir()
    raw = (Path(__file__).resolve().parents[1] / ".codex/config.toml").read_bytes()
    config.write_bytes(raw)
    assert workspace.setup(root, ["codex,cline"])["status"] == "pass"
    assert workspace.mcp_status(root)["clients"] == {
        "codex": "configured",
        "cline": "import_required",
    }
    assert workspace.uninstall(root)["status"] == "pass"
    assert config.read_bytes() == raw


@pytest.mark.parametrize(
    "schema, raw",
    [
        ("codex", b'# note\n[mcp_servers.old]\ncommand="old"\n'),
        ("codex", b'mcp_servers = { old = { command = "old" } }\n'),
        ("standard", b'\xef\xbb\xbf{ //note\r\n"mcpServers": {"old": {"url":"http://x/,}",},},}'),
        ("vscode", b'{"servers": { /* note */ }}'),
        ("opencode", b'{"mcp":{"timeout":{"startup":5000}}}'),
        ("opencode", b'{"mcp":{"servers":{"old":{}}}}'),
    ],
)
def test_config_roundtrip(schema: str, raw: bytes) -> None:
    """核对 TOML 和 JSONC 合并时的原有注释、嵌套容器和字符串。

    Args:
        schema: 客户端格式。
        raw: 原配置文件。
    """
    before = Config(raw, schema)
    if schema == "standard":
        assert before.document["mcpServers"]["old"]["url"] == "http://x/,}"
    installed = Config(before.render(False, before.depth), schema)
    assert installed.entry == installed.target
    restored = installed.render(True, before.depth)
    assert Config(restored, schema).document == Config(raw, schema).document
    if b"note" in raw:
        assert b"note" in restored
    if schema != "codex":
        assert restored == raw


def test_preserve_edits(root: Path) -> None:
    """用户修改阻止整批覆盖，恢复后补齐缺失项，保留用户新增的服务。

    Args:
        root: 隔离目录。
    """
    workspace.setup(root, ["cursor"])
    config = root / ".cursor/mcp.json"
    skill = root / ".agents/skills/fabloom-design/SKILL.md"
    original = skill.read_bytes()
    skill.write_bytes(b"custom")
    config.unlink()
    for operation in (workspace.update, workspace.repair, workspace.uninstall):
        result = operation(root)
        assert result["status"] == "fail" and result["conflicts"] == [
            skill.relative_to(root).as_posix()
        ]
        assert not config.exists()
    skill.write_bytes(original)
    assert workspace.status(root)["status"] == "missing"
    assert workspace.repair(root)["status"] == "pass"
    data = json.loads(config.read_bytes())
    data["mcpServers"]["old"] = {"command": "old"}
    config.write_text(json.dumps(data), encoding="utf8")
    assert not workspace.update(root)["changes"]
    workspace.uninstall(root)
    assert json.loads(config.read_bytes()) == {"mcpServers": {"old": {"command": "old"}}}


def test_ownership_and_backup(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """升级旧模板后保留备份，忽略安装前已由用户部署的相同技能。

    Args:
        root: 工作区目录。
        monkeypatch: 模拟新版本附带的参考文件。
    """
    user_file = root / ".agents/skills/fabloom-design/SKILL.md"
    user_file.parent.mkdir(parents=True)
    user_file.write_bytes((workspace.skill_root() / "fabloom-design/SKILL.md").read_bytes())
    workspace.setup(root, ["codex"])
    samples = workspace._examples()
    name = next(iter(samples))
    monkeypatch.setattr(workspace, "_examples", lambda: samples | {name: b"updated"})
    result = workspace.update(root)
    assert (root / result["backup"] / name).read_bytes() == samples[name]
    assert (root / name).read_bytes() == b"updated"
    workspace.uninstall(root)
    assert user_file.is_file()


def test_conflicting_service(root: Path) -> None:
    """遇到未知服务、损坏配置或重复键时保护原始文件。

    Args:
        root: 隔离目录。
    """
    root.mkdir()
    config = root / ".mcp.json"
    original = b'{"mcpServers":{"fabloom":{"command":"user"}}}'
    config.write_bytes(original)
    assert workspace.setup(root, ["claude"])["conflicts"] == [".mcp.json"]
    assert config.read_bytes() == original
    for invalid in (b"", b'{"x":0,"x":2}', b'{"mcpServers":[]}', b"[]"):
        config.write_bytes(invalid)
        with pytest.raises(ValueError, match="读取失败"):
            workspace.setup(root, ["claude"])
        assert config.read_bytes() == invalid
    assert not (root / workspace.MANIFEST).exists()


def test_rollback(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """模拟写入中断，核对已修改文件按原内容回滚。

    Args:
        root: 工作区目录。
        monkeypatch: 注入一次文件替换失败。
    """
    root.mkdir()
    (root / "first").write_bytes(b"original")
    replace = workspace._replace

    def interrupt(folder: Path, name: str, data: bytes | None) -> None:
        """在第三次替换前中断写入。

        Args:
            folder: 目标目录。
            name: 相对路径。
            data: 替换内容。

        Raises:
            OSError: 模拟写入失败。
        """
        if name == "last":
            raise OSError("模拟中断")
        replace(folder, name, data)

    monkeypatch.setattr(workspace, "_replace", interrupt)
    with pytest.raises(OSError, match="模拟中断"):
        workspace._commit(
            root, {"first": (b"original", b"new"), "second": (None, b"2"), "last": (None, b"3")}
        )
    assert (root / "first").read_bytes() == b"original"
    assert not (root / "second").exists()


def test_link_guard(root: Path) -> None:
    """拒绝经目录链接向工作区外写入配置。

    Args:
        root: 工作区目录。
    """
    root.mkdir()
    other = root.parent / "external"
    other.mkdir()
    if sys.platform == "win32":
        # Windows 的目录联接无需开启开发者模式，也会把写入重定向到外部目录。
        import _winapi

        _winapi.CreateJunction(str(other), str(root / ".agents"))
    else:
        (root / ".agents").symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError, match="链接"):
        workspace.setup(root, ["cursor"])
    assert not list(other.iterdir())
