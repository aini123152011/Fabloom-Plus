"""检查工程写入、原生证据、故障诊断及 AI 客户端的公共入口。"""

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError
from typer.testing import CliRunner

from fabloom import project
from fabloom.adapters.kicad.author import Drawing
from fabloom.adapters.kicad.read import board_data, native_check
from fabloom.checks import check_connectivity, check_layout, validate_contracts
from fabloom.cli import app
from fabloom.integration import install_skills

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples/vbus-monitor"
PLAN = SAMPLE.with_suffix(".json")
KICAD = pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad"
)


@pytest.fixture
def product(tmp_path: Path) -> Path:
    """在带空格的中文目录内复制可修改样例。

    Args:
        tmp_path: pytest 提供的临时目录。

    Returns:
        与参考工程完全隔离的产品目录。
    """
    return shutil.copytree(
        SAMPLE,
        tmp_path / "硬件 验证",
        ignore=shutil.ignore_patterns("audit", ".mcp-backups", "*.kicad_prl"),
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


def test_plan_conflict() -> None:
    """检查重复引脚在启动外部工具之前被拒绝。"""
    config = json.loads(PLAN.read_bytes())
    config["nets"]["GND"].append("R1.1")
    with pytest.raises(ValidationError, match="重复"):
        Drawing.model_validate(config)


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
            "datasheet",
            "pinmux",
            "electrical",
            "emc",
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
    for path in (ROOT / "skills").rglob("*.md"):
        relative = path.relative_to(ROOT / "skills")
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
    """以磁盘原生文件核对实际网表、地铜、ERC、DRC 和契约。

    Args:
        product: 隔离的 KiCad 样例。
    """
    sheet, _ = project.sources(product)
    plan = Drawing.model_validate_json(PLAN.read_bytes())
    actual = project.inspect_design(product)
    assert actual["schematic"]["nets"] == {n: sorted(p) for n, p in plan.nets.items()}
    assert native_check(sheet)["errors"] == 0
    assert check_layout(product)["drc"]["status"] == "pass"
    assert check_connectivity(product)["status"] == "pass"
    assert validate_contracts(product)["status"] == "pass"
    assert actual["board"]["mechanical"] == {"width_mm": 24, "height_mm": 14, "round_drills": []}
    assert actual["board"]["via_count"] == {"GND": 3}
    (zone,) = actual["board"]["zones"]
    assert zone["net"] == "GND" and zone["layers"] == ["B.Cu"] and zone["filled"]
    assert len(zone["outlines"][0]) >= 4


@KICAD
def test_disconnected_and_changed(product: Path) -> None:
    """模拟编辑器删除导线，验证快照捕获偏差和断网。

    Args:
        product: 可以修改的工程副本。
    """
    key = project.snapshot(product)["snapshot"]
    assert project.compare_design(product, key)["changes"] == {}
    sheet, _ = project.sources(product)
    text = sheet.read_text(encoding="utf-8")
    start = text.index("\n\t(wire\n")
    end = text.index("\n\t)", start) + 3
    sheet.write_text(text[:start] + text[end:], encoding="utf-8")
    assert check_connectivity(product)["status"] == "fail"
    assert native_check(sheet)["errors"] > 0
    changes = project.compare_design(product, key)["changes"]
    assert "schematic.nets./VBUS" in changes


@KICAD
def test_contract_failures(product: Path) -> None:
    """注入引脚冲突、越界孔和禁过孔网络并验证规则执行。

    Args:
        product: 可以修改的工程副本。
    """
    pinmap = product / "contracts/pinmap.json"
    pins = json.loads(pinmap.read_bytes())["pins"]
    pins[-1]["role"] = "crystal_clock"
    pins.append(dict(pins[0], voltage_v=1.8))
    pinmap.write_text(json.dumps({"pins": pins}), encoding="utf-8")
    (product / "contracts/mechanical.json").write_text(
        '{"width_mm":10,"height_mm":10,"holes":[{"x_mm":1,"y_mm":1,"diameter_mm":3}]}',
        encoding="utf-8",
    )
    report = validate_contracts(product)
    assert report["status"] == "fail" and len(report["issues"]) == 3
    assert check_layout(product)["crystal"] == [{"net": "GND", "via_count": 3, "status": "fail"}]


@KICAD
def test_failed_drawing_does_not_publish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """模拟服务误接线，确认原生网表复核失败后不发布候选目录。

    Args:
        tmp_path: 受控生成的目标目录。
        monkeypatch: 仅替换绘图服务，保留真实的 KiCad ERC 与回读。
    """
    root = tmp_path / "monitor"
    project.initialize(root, "vbus-monitor")
    plan = json.loads(PLAN.read_bytes())
    plan["nets"]["/OTHER"] = plan["nets"].pop("/VBUS")
    candidate = root / "wrong.json"
    project.write_json(candidate, plan)

    async def wrong_drawing(stage: Path, *_args: object) -> dict:
        """提供与声明网名不同的有效图纸。

        Args:
            stage: 临时输出目录。
            *_args: 与绘图服务保持相同的其余调用参数。

        Returns:
            空的工具能力记录。
        """
        shutil.copytree(SAMPLE / "hardware", stage)
        return {}

    monkeypatch.setattr(project, "draw", wrong_drawing)
    with pytest.raises(ValueError, match="回读与计划不一致"):
        project.generate(root, candidate)
    assert not list((root / "hardware").iterdir())
    assert not (root / ".fabloom.lock").exists()


@KICAD
def test_stdio(product: Path) -> None:
    """通过真实 stdio 客户端逐个调用已注册工具。

    Args:
        product: 已有原生工程的临时产品目录。
    """
    key = project.snapshot(product)["snapshot"]
    args = {"project": str(product)}
    climate = Path(__file__).resolve().parents[1] / "examples/climate"
    indicator = climate.parent / "indicator"
    constrained = shutil.copytree(climate, product.parent / "constraints")
    shutil.copytree(climate.parent / "constraints", constrained, dirs_exist_ok=True)
    calls = {
        "get_project_context": args,
        "compose_drawing": {"plan": str(PLAN)},
        "review_report": {"project": str(indicator), "output": str(product.parent / "review.html")},
        "get_design_rules": {"stage": "pcb"},
        "validate_contracts": args,
        "search_datasheets": {
            "project": str(climate),
            "filename": "C2909890.pdf",
            "page": 17,
            "query": "SDA",
        },
        "check_constraints": {"project": str(constrained)},
        "extract_datasheet": {"project": str(constrained), "ref": "U2", "pages": "11,21"},
        "inspect_design": args,
        "check_connectivity": args,
        "check_layout": args,
        "render_design": dict(args, region=[45, 40, 120, 53]),
        "compare_design": dict(args, snapshot_id=key),
        "estimate_cost": args,
        "compare_parts": {
            "project": str(climate),
            "alternatives": str(climate / "alternatives.json"),
            "setup": "3.00",
        },
        "simulate": {"project": str(indicator), "circuit": "indicator"},
        "assess_product": {"project": str(indicator)},
        "prepare_trial": {"project": str(indicator), "output": str(product.parent / "trial-form")},
        "check_stencil": {
            "project": str(climate),
            "archive": str(climate / "audit/easyeda/layers.zip"),
        },
        "verify_release": {"project": str(climate), "package": str(climate / "production")},
    }

    async def exercise() -> None:
        """检查服务工具清单、参数模式、结构化响应与局部 PNG。"""
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "fabloom.mcp"],
            env={
                "PYTHONUTF8": "1",
                "KICAD_CLI": str(shutil.which(os.getenv("KICAD_CLI", "kicad-cli"))),
            },
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            # 专业版只在连接本地编辑器时才能实测，本处核验其工具发现和签名。
            tools = {t.name: t for t in (await session.list_tools()).tools}
            assert tools.keys() == calls.keys() | {
                "easyeda_check",
                "revise_easyeda",
                "revise_board",
                "record_trial",
            }
            assert "manifest" in tools["easyeda_check"].inputSchema["required"]
            for tool in ("revise_board", "revise_easyeda"):
                assert {"plan", "output"} <= set(tools[tool].inputSchema["required"])
            assert "report" in tools["record_trial"].inputSchema["required"]
            for name, arguments in calls.items():
                response = await session.call_tool(name, arguments)
                assert not response.isError, response.content
                data = response.structuredContent
                if name == "review_report":
                    assert data and data["status"] == "missing" and data["assembly_count"] == 4
                    assert Path(data["output"]).is_file()
                    continue
                if name in ("estimate_cost", "assess_product") or (
                    name == "simulate" and not shutil.which("ngspice")
                ):
                    assert data and data["status"] == "missing"
                    continue
                assert data and data.get("status") not in ("fail", "missing", "error")
                if name == "search_datasheets":
                    assert data["matches"][0]["page"] == 17
                if name == "check_constraints":
                    assert data["status"] == "manual_review" and data["results"]
                if name == "extract_datasheet":
                    assert data["draft"]["electrical"]["pinmux"]["U2.3"]["gpio"] == 4
                if name == "render_design":
                    assert Path(data["images"][0]).read_bytes().startswith(b"\x89PNG")
                if name == "compare_design":
                    assert data["changes"] == {}

    asyncio.run(exercise())


@pytest.mark.skipif(not shutil.which("ngspice"), reason="需要 Ngspice")
def test_spice_boundaries(tmp_path: Path) -> None:
    """检查直流边界、功耗和截止频率，捕获退出码为零的测量失败。

    Args:
        tmp_path: Ngspice 日志输出目录。
    """
    log = tmp_path / "monitor.log"
    subprocess.run(
        ["ngspice", "-b", "-o", str(log), str(SAMPLE / "simulation/monitor.cir")],
        timeout=30,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    output = log.read_text(encoding="utf-8", errors="replace")
    expected = {
        "adc_low": 2.375,
        "adc_nominal": 2.5,
        "adc_high": 2.625,
        "max_current": 0.0002625,
        "max_r1_power": 0.0006890625,
        "cutoff_hz": 318.31,
    }
    for metric, value in expected.items():
        match = re.search(rf"^{metric}\s*=\s*([-+.e\d]+)", output, re.MULTILINE)
        assert match and float(match[1]) == pytest.approx(value, rel=1e-4), output
