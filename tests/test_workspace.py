"""验证多客户端安装、共享文件归属和升级事务。"""

import json
import sys
from pathlib import Path

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from typer.testing import CliRunner

from fabloom import cli
from fabloom.cli import app
from fabloom.workspace import agent_menu, agents, files
from fabloom.workspace import manager as workspace
from fabloom.workspace.agents import AGENTS


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """提供尚未创建的独立工作区。

    Args:
        tmp_path: 临时目录。

    Returns:
        含中文和空格的工作区路径。
    """
    return tmp_path / "多客户端 验证"


def test_all_agents(tmp_path: Path) -> None:
    """通过命令行安装所有客户端，检查技能目录、共享资源和卸载。

    Args:
        tmp_path: 全量安装工作区。
    """
    installed = CliRunner().invoke(app, ["setup", str(tmp_path), "--all"])
    assert installed.exit_code == 0, installed.output
    report = json.loads(installed.stdout)
    assert report["agents"] == {key: client.skills for key, client in AGENTS.items()}
    expected = set(workspace.skill_names())
    for client in AGENTS.values():
        entries = (tmp_path / client.skills).glob("fabloom-*/SKILL.md")
        assert {entry.parent.name for entry in entries} == expected
        assert (tmp_path / client.skills / "fabloom-pcb/references/power.md").is_file()
    allowed = {tmp_path / client.skills for client in AGENTS.values()}
    allowed.add(tmp_path / ".fabloom/knowledge/lessons")
    for path in tmp_path.rglob("*"):
        if path.is_file() and path != tmp_path / workspace.MANIFEST:
            assert allowed.intersection(path.parents), path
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
    assert workspace.setup(root, dry_run=True)["agents"] == {"universal": ".agents/skills"}
    assert not root.exists()
    with pytest.raises(ValueError, match="未知客户端"):
        workspace.setup(root, ["invalid"])
    with pytest.raises(ValueError, match="只能选择"):
        workspace.setup(root, ["codex"], True)
    assert not root.exists()
    (root / ".claude").mkdir(parents=True)
    config = root / "opencode.jsonc"
    original = b'{ // local preferences\n  "theme": "dark",\n}'
    config.write_bytes(original)
    result = workspace.setup(root)
    assert result["agents"] == {"claude-code": ".claude/skills", "opencode": ".agents/skills"}
    assert not workspace.setup(root, ["claude,opencode", "claude-code"])["changes"]
    assert agents.detect_agents(root) == ["claude-code", "opencode"]
    assert config.read_bytes() == original


def test_zcode_workspace(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """验证桌面客户端发现，安装、修复和卸载均跳过用户配置。

    Args:
        root: 临时工作区。
        monkeypatch: 隔离本机命令和设置目录。
    """
    monkeypatch.setattr(agents.shutil, "which", lambda executable: None)
    monkeypatch.setattr(Path, "home", lambda: root.parent / "user")
    desktop = Path.home() / ".zcode/cli/config.json"
    desktop.parent.mkdir(parents=True)
    desktop.write_bytes(b"{}")
    assert agents.detect_agents(root) == ["zcode"]
    config = root / ".zcode/config.json"
    config.parent.mkdir(parents=True)
    config.write_bytes(b"broken")
    assert workspace.setup(root, ["zcode"])["agents"] == {"zcode": ".zcode/skills"}
    entries = (root / ".zcode/skills").glob("fabloom-*/SKILL.md")
    assert sorted(entry.parent.name for entry in entries) == workspace.skill_names()
    assert not workspace.repair(root)["changes"]
    assert workspace.uninstall(root, ["zcode"])["status"] == "pass"
    assert config.read_bytes() == b"broken" and desktop.read_bytes() == b"{}"


def test_shared_resources(root: Path) -> None:
    """分端卸载时保护共享的技能目录和产品资料。

    Args:
        root: 隔离目录。
    """
    workspace.setup(root, ["claude", "copilot-cli,cursor,trae,trae-cn"])
    shared = root / ".agents/skills/fabloom-design/SKILL.md"
    product = root / "product.json"
    product.write_bytes(b"{}")
    workspace.uninstall(root, ["claude", "trae", "cursor"])
    assert shared.exists()
    assert (root / ".trae/skills/fabloom-design/SKILL.md").exists()
    assert not (root / ".claude/skills/fabloom-design/SKILL.md").exists()
    workspace.uninstall(root)
    assert not shared.exists()
    assert product.read_bytes() == b"{}"


def test_manifest_scope(root: Path) -> None:
    """篡改客户端目录或文件归属时拒绝操作，避免卸载用户文件。

    Args:
        root: 独立工作区。
    """
    workspace.setup(root, ["opencode"])
    config = root / "opencode.json"
    original = b'{"theme":"dark"}'
    config.write_bytes(original)
    manifest = root / workspace.MANIFEST
    state = json.loads(manifest.read_bytes())
    state["agents"]["opencode"] = config.name
    manifest.write_text(json.dumps(state), encoding="utf8")
    with pytest.raises(ValueError, match="客户端清单异常"):
        workspace.update(root)
    state["agents"]["opencode"] = AGENTS["opencode"].skills
    state["files"][config.name] = {"digest": workspace._hash(original), "owned": True}
    manifest.write_text(json.dumps(state), encoding="utf8")
    with pytest.raises(ValueError, match="未登记的文件"):
        workspace.uninstall(root)
    assert config.read_bytes() == original


def test_preserve_edits(root: Path) -> None:
    """用户修改阻止整批覆盖，恢复后补齐缺失项。

    Args:
        root: 隔离目录。
    """
    workspace.setup(root, ["cursor"])
    skill = root / ".agents/skills/fabloom-design/SKILL.md"
    original = skill.read_bytes()
    skill.write_bytes(b"custom")
    for operation in (workspace.update, workspace.repair, workspace.uninstall):
        assert operation(root)["conflicts"] == [skill.relative_to(root).as_posix()]
        assert skill.read_bytes() == b"custom"
    skill.unlink()
    assert workspace.status(root)["status"] == "missing"
    assert workspace.repair(root)["status"] == "pass"
    assert skill.read_bytes() == original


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
    lessons = workspace._lessons()
    name = next(iter(lessons))
    monkeypatch.setattr(workspace, "_lessons", lambda: lessons | {name: b"updated"})
    result = workspace.update(root)
    assert (root / result["backup"] / name).read_bytes() == lessons[name]
    assert (root / name).read_bytes() == b"updated"
    workspace.uninstall(root)
    assert user_file.is_file()


def test_retired_skills(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """旧工作区升级只迁移未被改写的受管入口，保留自建文件和可恢复备份。

    Args:
        root: 隔离的旧工作区。
        monkeypatch: 临时提供上一版的技能清单。
    """
    previous = workspace.skill_files()
    previous.pop("fabloom-electrical/references/pinmux.md")
    previous.pop("fabloom-pcb/references/emc.md")
    previous["fabloom-pinmux/SKILL.md"] = b"old pinmux"
    previous["fabloom-emc/SKILL.md"] = b"old emc"
    directory = root / ".agents/skills"
    custom = directory / "fabloom-emc/SKILL.md"
    custom.parent.mkdir(parents=True)
    custom.write_bytes(b"old emc")
    with monkeypatch.context() as old:
        old.setattr(workspace, "skill_files", lambda: previous)
        workspace.setup(root, ["codex", "cursor"])
    pin = ".agents/skills/fabloom-pinmux/SKILL.md"
    managed = root / pin
    assert pin in workspace.update(root, dry_run=True)["changes"]
    assert managed.read_bytes() == b"old pinmux"
    managed.write_bytes(b"user pinmux")
    assert workspace.update(root)["conflicts"] == [pin]
    assert managed.read_bytes() == b"user pinmux"
    managed.write_bytes(b"old pinmux")
    result = workspace.update(root)
    assert (root / result["backup"] / pin).read_bytes() == b"old pinmux"
    assert not managed.exists()
    assert (directory / "fabloom-electrical/references/pinmux.md").is_file()
    assert (directory / "fabloom-pcb/references/emc.md").is_file()
    assert not workspace.update(root)["changes"]
    assert workspace.uninstall(root)["status"] == "pass"
    assert custom.read_bytes() == b"old emc"


def test_rollback(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """模拟写入中断，核对已修改文件按原内容回滚。

    Args:
        root: 工作区目录。
        monkeypatch: 注入一次文件替换失败。
    """
    root.mkdir()
    (root / "first").write_bytes(b"original")
    replace = files._replace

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

    monkeypatch.setattr(files, "_replace", interrupt)
    with pytest.raises(OSError, match="模拟中断"):
        files._commit(
            root, {"first": (b"original", b"new"), "second": (None, b"2"), "last": (None, b"3")}
        )
    assert (root / "first").read_bytes() == b"original"
    assert not (root / "second").exists()


def test_link_guard(root: Path) -> None:
    """拒绝经目录链接向工作区外写入技能。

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
