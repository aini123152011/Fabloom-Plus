"""检查工程写入、原生证据、故障诊断及 AI 客户端的公共入口。"""

import json
import os
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from fabloom import project
from fabloom.adapters.kicad.read import board_data, native_check
from fabloom.cli import app
from fabloom.design import generate
from fabloom.models.schematic import Drawing
from fabloom.project.history import snapshot_diff
from fabloom.verification import check_connectivity, check_layout, validate_contracts
from fabloom.workspace.integration import install_skills

ROOT = Path(__file__).resolve().parents[1]
KICAD = pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad"
)


def test_initialization_and_lock(tmp_path: Path) -> None:
    """确认重复初始化、竞争写入和缺失契约均有明确诊断。

    Args:
        tmp_path: 临时产品根目录。
    """
    root = tmp_path / "试验板"
    runner = CliRunner()
    assert runner.invoke(app, ["init", str(root), "--full"]).exit_code == 0
    assert runner.invoke(app, ["init", str(root)]).exit_code == 2
    assert validate_contracts(root)["status"] == "missing"
    assert check_connectivity(root)["status"] == "missing"
    with project.writer(root):
        with pytest.raises(ValueError, match="写入锁"), project.writer(root):
            pytest.fail("两个写入者同时获得了锁")
        assert (root / ".fabloom.lock").exists()
    assert not (root / ".fabloom.lock").exists()


def test_publish_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """复现 Windows 短暂占用目录的情形，确认重试成功且保留已发布目录。

    Args:
        tmp_path: 存放暂存目录和发布结果的临时目录。
        monkeypatch: 在首次重命名时注入 Windows 拒绝访问错误。
    """
    stage = tmp_path / "stage"
    destination = tmp_path / "published"
    stage.mkdir()
    original = Path.rename
    calls = 0

    def rename(path: Path, target: Path) -> Path:
        """仅在第一次调用时模拟系统拒绝移动父目录。

        Args:
            path: 需要移动的暂存目录。
            target: 新目录的路径。

        Returns:
            成功重命名后的目录路径。

        Raises:
            PermissionError: 第一次移动时目录仍被占用。
        """
        nonlocal calls
        calls += 1
        if calls == 1:
            error = PermissionError("目录占用")
            error.winerror = 5
            raise error
        return original(path, target)

    monkeypatch.setattr(Path, "rename", rename)
    project.publish_directory(stage, destination)
    assert calls == 2 and destination.is_dir()
    stage.mkdir()
    with pytest.raises(FileExistsError):
        project.publish_directory(stage, destination)
    assert calls == 2 and stage.is_dir()


def test_plan_conflict(drawing: dict) -> None:
    """检查重复引脚在启动外部工具之前被拒绝。

    Args:
        drawing: 含两端点的独立绘图计划。
    """
    drawing["nets"]["/LINK"].append("P1.1")
    with pytest.raises(ValidationError, match="重复"):
        Drawing.model_validate(drawing)


def test_skills(tmp_path: Path) -> None:
    """检查技能可重复安装且保留用户修改。

    Args:
        tmp_path: 模拟客户端工作区。
    """
    installed = install_skills(tmp_path)
    assert installed == install_skills(tmp_path)
    assert set(installed["skills"]) == {
        f"fabloom-{name}"
        for name in (
            "design",
            "brainstorm",
            "continue",
            "datasheet",
            "electrical",
            "schematic",
            "review",
            "sourcing",
            "pcb",
            "simulation",
            "firmware",
            "enclosure",
            "companion",
        )
    }
    sources = {p.relative_to(ROOT / "skills") for p in (ROOT / "skills").rglob("*.md")}
    mirror = ROOT / ".agents/skills"
    assert {p.relative_to(mirror) for p in mirror.rglob("*.md")} == sources
    for relative in sources:
        path = ROOT / "skills" / relative
        assert (ROOT / ".agents/skills" / relative).read_bytes() == path.read_bytes()
        assert (Path(installed["directory"]) / relative).read_bytes() == path.read_bytes()
    reference = Path(installed["directory"]) / "fabloom-pcb/references/routing.md"
    reference.write_text("本地走线规范", encoding="utf8")
    with pytest.raises(ValueError, match="内容不同"):
        install_skills(tmp_path)
    reference.unlink()
    install_skills(tmp_path)
    assert reference.is_file()
    local = Path(installed["directory"]) / "fabloom-design/SKILL.md"
    local.write_text("本地修改", encoding="utf-8")
    with pytest.raises(ValueError, match="内容不同"):
        install_skills(tmp_path)
    assert local.read_text(encoding="utf-8") == "本地修改"


def test_old_net_ids_and_duplicate_pads(tmp_path: Path) -> None:
    """检查数字网号映射并拒绝同号异网焊盘。

    Args:
        tmp_path: 临时板文件的目录。
    """
    path = tmp_path / "test.kicad_pcb"
    text = '(kicad_pcb (net 3 "CLK") (footprint "X" (property "Reference" "Y1") (layer "F.Cu") (at 1 2) (pad "1" smd rect (net 3 "CLK"))) (via (at 1 2) (net 3)))'
    path.write_text(text, encoding="utf-8")
    assert board_data(path)["via_count"] == {"CLK": 1}
    path.write_text(
        text.replace("(at 1 2) (pad", '(at 1 2) (pad "1" smd rect (net "GND")) (pad'),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="同号"):
        board_data(path)


def test_mechanical_evidence(tmp_path: Path) -> None:
    """用旋转封装核对孔心变换，并区分尺寸错误、证据缺失与人工复核。

    Args:
        tmp_path: 仅启用机械契约的测试工程目录。
    """
    root = tmp_path / "mechanical"
    project.initialize(root)
    _, board = project.sources(root)
    project.write_json(
        root / "contracts/mechanical.json",
        {"width_mm": 24, "height_mm": 14, "holes": [{"x_mm": 5, "y_mm": 3, "diameter_mm": 2}]},
    )
    assert validate_contracts(root)["status"] == "missing"
    text = """(kicad_pcb
        (gr_rect (start 100 70) (end 124 84) (layer "Edge.Cuts"))
        (footprint "MountingHole:Test" (layer "F.Cu") (at 104 75 90)
            (property "Reference" "H1")
            (pad "" np_thru_hole circle (at 2 1) (drill 2))))"""
    board.write_text(text, encoding="utf-8")
    assert validate_contracts(root)["status"] == "pass"
    board.write_text(text.replace("124 84", "125 84").replace("104 75", "105 75"), encoding="utf-8")
    report = validate_contracts(root)
    assert report["status"] == "fail"
    assert board_data(board)["mechanical"]["width_mm"] == 25
    assert "PCB 板框" in report["issues"][0]
    assert "安装孔 1" in report["issues"][1]
    board.write_text(text.replace("gr_rect", "gr_line"), encoding="utf-8")
    assert validate_contracts(root)["status"] == "manual_review"
    board.write_text(text.replace("Edge.Cuts", "Dwgs.User"), encoding="utf-8")
    assert validate_contracts(root)["status"] == "missing"


@KICAD
def test_native_roundtrip(product: Path) -> None:
    """以磁盘原生文件核对实际网表、ERC、DRC 和契约。

    Args:
        product: 临时生成的 KiCad 工程。
    """
    sheet, _ = project.sources(product)
    plan = Drawing.model_validate_json((product / "drawing.json").read_bytes())
    actual = project.inspect_design(product)
    assert actual["schematic"]["nets"] == {n: sorted(p) for n, p in plan.nets.items()}
    assert native_check(sheet)["errors"] == 0
    assert check_layout(product)["drc"]["status"] == "pass"
    assert check_connectivity(product)["status"] == "pass"
    assert validate_contracts(product)["status"] == "pass"
    size = actual["board"]["mechanical"]
    assert (size["width_mm"], size["height_mm"]) == (20, 10)
    assert len(actual["board"]["mechanical"]["round_drills"]) == 2


@KICAD
def test_disconnected_and_changed(product: Path) -> None:
    """模拟编辑器删除导线，验证快照捕获偏差和断网。

    Args:
        product: 可以修改的工程副本。
    """
    key = project.snapshot(product)["snapshot"]
    manifest = product / "audit/snapshots" / key / "design.json"
    old = json.loads(manifest.read_bytes())
    old["schematic"].pop("functions")
    old["board"].pop("pad_centers_mm")
    manifest.write_text(json.dumps(old), encoding="utf8")
    reviewed = project.inspect_design(product, include_fills=True)
    assert snapshot_diff(product, key, reviewed=reviewed)[0] == {}
    assert project.compare_design(product, key)["changes"] == {}
    sheet, _ = project.sources(product)
    text = sheet.read_text(encoding="utf-8")
    sheet.write_text(
        "\n".join(line for line in text.splitlines() if "(wire " not in line), encoding="utf8"
    )
    assert check_connectivity(product)["status"] == "fail"
    with pytest.raises(ValueError, match="复核后发生变化"):
        snapshot_diff(product, key, reviewed=reviewed)
    assert native_check(sheet)["errors"] > 0
    changes = project.compare_design(product, key)["changes"]
    assert "schematic.nets./LINK" in changes


@KICAD
def test_contract_failures(product: Path) -> None:
    """注入引脚冲突、越界孔和禁过孔网络并验证规则执行。

    Args:
        product: 可以修改的工程副本。
    """
    pinmap = product / "contracts/pinmap.json"
    pins = json.loads(pinmap.read_bytes())["pins"]
    _, board = project.sources(product)
    via = '(via (at 109 75) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (net 1))'
    board.write_text(board.read_text(encoding="utf8")[:-1] + via + ")", encoding="utf8")
    pins[-1]["role"] = "crystal_clock"
    pins.append(dict(pins[0], voltage_v=1.8))
    pinmap.write_text(json.dumps({"pins": pins}), encoding="utf-8")
    (product / "contracts/mechanical.json").write_text(
        '{"width_mm":10,"height_mm":10,"holes":[{"x_mm":1,"y_mm":1,"diameter_mm":3}]}',
        encoding="utf-8",
    )
    report = validate_contracts(product)
    assert report["status"] == "fail" and len(report["issues"]) == 3
    assert check_layout(product)["crystal"] == [{"net": "/LINK", "via_count": 1, "status": "fail"}]


@KICAD
def test_failed_drawing_does_not_publish(tmp_path: Path, product: Path) -> None:
    """从真实单页工程验证错误预期不发布，正确预期可重试并复核焊盘。

    Args:
        tmp_path: 受控生成的目标目录。
        product: 待导入的原生输入。
    """
    root = tmp_path / "imported"
    source = product / "hardware"
    drawing = product / "drawing.json"
    project.initialize(root, "test")
    assert generate(root, drawing)["status"] == "missing"
    plan = json.loads((product / "drawing.json").read_bytes())
    plan["nets"]["/OTHER"] = plan["nets"].pop("/LINK")
    candidate = root / "wrong.json"
    project.write_json(candidate, plan)
    with pytest.raises(ValueError, match="回读与计划不一致"):
        generate(root, candidate, source)
    assert not list((root / "hardware").iterdir())
    assert not (root / ".fabloom.lock").exists()
    report = generate(root, drawing, source, True)
    assert report["status"] == "pass" and Path(report["source"]) == source
    assert report["operation"] == "publish_hardware"
    assert (root / "hardware/test.kicad_pcb").is_file()


@KICAD
def test_cli_workflow(product: Path) -> None:
    """通过 CLI 验证实际业务入口、状态码和导出图面。

    Args:
        product: 已有原生工程的临时产品目录。
    """
    key = project.snapshot(product)["snapshot"]
    calls = {
        "context": [product],
        "compose": [product / "drawing.json"],
        "rules": ["--stage", "pcb"],
        "validate": [product],
        "inspect": [product],
        "connectivity": [product],
        "layout": [product],
        "render": [product, "--region", 45, "--region", 40, "--region", 45, "--region", 25],
        "compare": [product, key],
        "cost": [product],
    }
    runner = CliRunner()
    for name, args in calls.items():
        response = runner.invoke(app, [name, *map(str, args)])
        assert response.exit_code == 0, (name, response.output, response.exception)
        data = json.loads(response.stdout)
        if name == "render":
            assert Path(data["images"][0]).read_bytes().startswith(b"\x89PNG")
        if name == "compare":
            assert data["changes"] == {}


def test_cli_help() -> None:
    """按工作阶段展示 CLI 命令，隐藏旧版技能安装命令。"""
    runner = CliRunner()
    help_out = runner.invoke(app, ["--help"])
    assert help_out.exit_code == 0
    for panel in ("工作区与客户端", "工程与原理图", "手册与选型", "PCB 与仿真", "制造与验收"):
        assert panel in help_out.stdout
    assert "install-skills" not in help_out.stdout


@pytest.mark.parametrize("index", [0, 1])
def test_incomplete_layout(tmp_path: Path, index: int) -> None:
    """缺少成对文档时先报告缺件，避免启动 KiCad 解析单个文件。

    Args:
        tmp_path: 隔离工程目录。
        index: 零为仅有原理图，一为仅有 PCB。
    """
    project.initialize(tmp_path, "partial")
    project.sources(tmp_path)[index].write_text("partial", encoding="utf8")
    result = check_layout(tmp_path)
    assert result["status"] == "missing" and "PCB" in result["reason"]
