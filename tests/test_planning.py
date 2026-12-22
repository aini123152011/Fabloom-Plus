"""通过独立工程核对需求探索、方案初筛、任务依赖和跨会话恢复。"""

import json
import os
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from fabloom.cli import app
from fabloom.project import design_revision, initialize, write_json


def run(*args: str | Path, code: int = 0) -> dict:
    """从公开命令入口核对状态码并解析输出。

    Args:
        *args: 子命令、工程和选项。
        code: 预期退出码，默认成功。

    Returns:
        JSON 结果。
    """
    result = CliRunner().invoke(app, list(map(str, args)))
    assert result.exit_code == code, (result.exception, result.output)
    return json.loads(result.stdout)


def test_product_modules(tmp_path: Path) -> None:
    """验证模块选择、批量操作、停用与重新启用时的原文件及任务。

    Args:
        tmp_path: 含旧工程和新工程的独立工作区。
    """
    project = tmp_path / "sensor"
    run("init", project, "--module", "companion", "--module", "enclosure")
    info = run("modules", "list", project)
    assert info["modules"] == ["hardware", "enclosure", "software"]
    assert info["stages"]["software"]["skills"] == ["fabloom-companion"]
    assert not (project / "firmware").exists()
    assert (project / "contracts/protocol.md").exists()
    assert not (project / "contracts/pinmap.json").exists()
    run("task", "create", project, "client", "采集", "--stage", "companion")
    (project / "tasks/client/plan.md").write_bytes(b"serial")
    assert set(run("impact", project)["reviews"]) == {"software"}
    path = project / "software/client.py"
    path.write_bytes(b"local")
    config = project / "product.json"
    before = config.read_bytes()
    run("modules", "disable", project, "hardware", "software", code=2)
    run("modules", "enable", project, "firmware", "bad", code=2)
    preview = run("modules", "enable", project, "firmware", "--dry-run")
    assert preview["create"] == ["firmware", "contracts/pinmap.json"]
    assert not (project / "contracts/pinmap.json").exists()
    assert config.read_bytes() == before and not (project / "firmware").exists()
    run("modules", "disable", project, "companion,enclosure")
    assert run("continue", project)["task"] is None
    row = run("task", "list", project)["tasks"][0]
    assert not row["enabled"] and not row["ready"]
    assert run("context", project, "--task", "client", code=2)["skills"] == []
    assert run("stage-check", project, "--stage", "companion", code=2)["checks"] == {}
    run("task", "update", project, "client", "--status", "in_progress", code=2)
    run("task", "create", project, "code", "写固件", "--stage", "firmware", code=2)
    assert path.read_bytes() == b"local"
    run("modules", "enable", project, "enclosure", "companion")
    assert run("continue", project)["task"]["id"] == "client"
    assert run("context", project, "--task", "client")["skills"] == ["fabloom-companion"]
    assert config.read_bytes() == before
    old = tmp_path / "old"
    old.mkdir()
    write_json(old / "product.json", {"name": "old", "pending": ["旧设计"]})
    run("modules", "enable", old, "firmware", "simulation")
    saved = json.loads((old / "product.json").read_bytes())
    assert saved["pending"] == ["旧设计"] and "version" not in saved
    assert (old / "firmware").is_dir() and (old / "simulation").is_dir()
    assert json.loads((old / "contracts/pinmap.json").read_bytes()) == {"pins": []}


def test_module_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """配置发布中断时仅撤回本次创建的模板和目录，允许再次启用。

    Args:
        tmp_path: 已填写部分契约的硬件工程。
        monkeypatch: 模拟配置写入失败。
    """
    initialize(tmp_path, "controller")
    config = tmp_path / "product.json"
    original = config.read_bytes()
    protocol = tmp_path / "contracts/protocol.md"
    protocol.write_bytes(b"serial")
    args = ("modules", "enable", tmp_path, "firmware,companion")

    def interrupt(candidate: Path, target: Path) -> None:
        """模拟产品配置被编辑器占用。

        Args:
            candidate: 待替换的配置文件。
            target: 原产品配置。

        Raises:
            OSError: 当前配置被占用。
        """
        assert target == config and candidate.is_file()
        raise OSError("文件占用")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", interrupt)
        assert "文件占用" in run(*args, code=2)["message"]
    assert config.read_bytes() == original
    assert not (tmp_path / "contracts/pinmap.json").exists()
    assert not (tmp_path / "firmware").exists() and not (tmp_path / "software").exists()
    assert run(*args)["modules"] == ["hardware", "firmware", "software"]
    assert protocol.read_bytes() == b"serial" and run(*args)["create"] == []


def test_hardware_session(tmp_path: Path) -> None:
    """核对跨会话恢复、受限阶段和改版复查命令的临时范围。

    Args:
        tmp_path: 启用全部模块的临时工程。
    """
    initialize(tmp_path, "controller", full=True)
    run("task", "create", tmp_path, "board", "布板", "--stage", "pcb")
    run("task", "create", tmp_path, "code", "开发固件", "--stage", "firmware")
    run("task", "update", tmp_path, "code", "--status", "in_progress")
    run("task", "create", tmp_path, "final", "总验收", "--stage", "acceptance")
    run("task", "create", tmp_path, "wait", "联调", "--depends-on", "code")
    (tmp_path / "contracts/mechanical.json").write_text('{"width_mm":20,"height_mm":10}')
    original = design_revision(tmp_path)
    limited = run("continue", tmp_path, "--only", "hardware")
    assert limited["ready"] == ["board"] and limited["blocked"] == {"wait": ["code"]}
    assert limited["task"]["id"] == "board"
    assert "enclosure" in limited["impact"]["deferred"]
    assert "enclosure" not in limited["impact"]["reviews"]
    result = run(*limited["context_command"][1:])
    assert result["active_modules"] == ["hardware"]
    assert set(result["contracts"]) == {"mechanical.json"}
    review = limited["impact"]["reviews"]["pcb"]
    assert run(*review["command"][1:], code=2)["active_modules"] == ["hardware"]
    for stage in ("firmware", "enclosure", "software", "companion", "simulation", "acceptance"):
        result = run("stage-check", tmp_path, "--stage", stage, "--only", "hardware", code=2)
        assert result["checks"] == {}
    run("continue", tmp_path, "--task", "code", "--only", "hardware", code=2)
    run("context", tmp_path, "--task", "code", "--stage", "pcb", "--only", "hardware", code=2)
    assert run("continue", tmp_path)["task"]["id"] == "code"
    assert design_revision(tmp_path) == original


def test_scoped_assessment(tmp_path: Path) -> None:
    """停用专业交付时保存原计划并排除旧产物、测量项与仿真。

    Args:
        tmp_path: 产品和测量表独立存放的临时工作区。
    """
    project = tmp_path / "sensor"
    initialize(project, full=True)
    criterion = {"description": "通断", "unit": "bool", "minimum": 1, "maximum": 1}
    plan = {
        "artifacts": ["firmware/main.bin", "enclosure/case.stl", "software/client", "board.csv"],
        "circuits": ["transient"],
        "checks": {"board": criterion, "boot": {**criterion, "module": "firmware"}},
    }
    write_json(project / "qualification.json", plan)
    run("modules", "disable", project, "firmware", "enclosure", "companion", "simulation")
    before = design_revision(project)
    (project / "firmware/old.c").write_bytes(b"local")
    result = run("assess", project, code=2)
    assert before == result["revision"] and result["modules"] == ["hardware"]
    assert "board.csv" in result["missing"] and "firmware/main.bin" not in result["missing"]
    assert "simulation/transient" not in result["checks"]
    assert result["criteria"] == {"board": criterion}
    target = tmp_path / "measurements"
    run("prepare-trial", project, target)
    assert json.loads((target / "criteria.json").read_bytes())["artifacts"] == ["board.csv"]
    run("modules", "enable", project, "firmware")
    active = run("assess", project, code=2)
    assert "firmware/main.bin" in active["missing"] and "boot" in active["criteria"]
    assert json.loads((project / "qualification.json").read_bytes()) == plan


def test_exploration(tmp_path: Path) -> None:
    """比较超预算、空间冲突、待询和已选路线，复核用户的最终选择。

    Args:
        tmp_path: 独立临时工程目录。
    """
    root = tmp_path / "桌面监测器"
    run("init", root, "--eda", "easyeda")
    write_json(root / "contracts/cost.json", {"currency": "CNY", "bom_per_board": "35"})
    write_json(root / "contracts/mechanical.json", {"width_mm": 42, "height_mm": 30})
    started = run("brainstorm", root, "idea", "桌面环境监测", "--question", "需要联网吗？")
    assert started["context"]["architecture"] and started["context"]["product"]["eda"] == "easyeda"
    proposal = Path(started["directory"]) / "proposal.json"
    assert run("feasibility", root, "idea", code=2)["next_question"] == "需要联网吗？"
    run("brainstorm", root, "idea", "重复任务", code=2)
    draft = json.loads(proposal.read_bytes())
    assert draft["questions"] == ["需要联网吗？"]
    demand = dict(input_v=[4.75, 5.25], peak_ma=110, average_ma=50, width_mm=40, height_mm=30)
    local = dict(solution="本地显示", features=["显示"], demand=demand, bom_per_board="30")
    radio = dict(
        local,
        solution="无线同步",
        demand=dict(demand, peak_ma=501, width_mm=44),
        bom_per_board="37.55",
    )
    draft.update(
        must_have=["显示"],
        acceptance=["每十秒刷新一次"],
        questions=[],
        limits=dict(supply_v=5, peak_ma=500, power_mw=300, width_mm=48),
        routes=dict(radio=radio, local=local),
    )
    proposal.write_text(json.dumps(draft), encoding="utf-8")
    restored = run("continue", root)
    assert restored["changes"]["modified"] == ["tasks/idea/proposal.json"]
    result = run("feasibility", root, "idea", code=2)
    assert result["recommended"] == "local" and result["selected"] is None
    assert result["routes"]["local"]["margins"]["power_mw"] == "50"
    assert result["routes"]["local"]["cost"]["remaining"] == "5"
    failed = result["routes"]["radio"]
    assert failed["status"] == "fail" and failed["cost"]["remaining"] == "-2.55"
    assert float(failed["margins"]["width_mm"]) == -2 and failed["margins"]["peak_ma"] == "-1"
    draft.update(selected="radio", reason="试算超预算路线")
    proposal.write_text(json.dumps(draft), encoding="utf-8")
    assert run("feasibility", root, "idea", code=1)["selected"] == "radio"
    draft["routes"]["local"]["features"] = []
    proposal.write_text(json.dumps(draft), encoding="utf-8")
    assert run("feasibility", root, "idea", code=1)["recommended"] is None


def test_resume_dependencies(tmp_path: Path) -> None:
    """恢复进行中的任务，阻止跨过失效的上游证据或写入循环依赖。

    Args:
        tmp_path: 隔离的产品目录。
    """
    initialize(tmp_path, "sensor")
    run("task", "create", tmp_path, "power", "电源预算", "--scope", "USB", "--scope", "LDO")
    run("task", "create", tmp_path, "draw", "原理图", "--depends-on", "power")
    run("task", "create", tmp_path, "pcb", "板图", "--depends-on", "draw")
    assert run("continue", tmp_path)["ready"] == ["power"]
    run("task", "update", tmp_path, "draw", "--status", "in_progress", code=2)
    run("task", "update", tmp_path, "power", "--depends-on", "pcb", code=2)
    run("task", "create", tmp_path, "../escape", "越界", code=2)
    run("task", "create", tmp_path, "new", "未知依赖", "--depends-on", "missing", code=2)
    run("task", "update", tmp_path, "power", "--evidence", "../external", code=2)
    assert len(run("task", "list", tmp_path)["tasks"]) == 3
    completed = run(
        "task", "update", tmp_path, "power", "--status", "done", "--evidence", "spec.md"
    )
    assert completed["task"]["scope"] == ["USB", "LDO"]
    run("task", "update", tmp_path, "draw", "--status", "done", "--note", "手册已核对")
    run("task", "update", tmp_path, "pcb", "--status", "in_progress", "--next-step", "定板框")
    assert run("continue", tmp_path)["task"]["next_step"] == "定板框"
    (tmp_path / "spec.md").write_text("变更电源规格", encoding="utf-8")
    result = run("continue", tmp_path)
    assert result["task"]["stale_evidence"] == ["spec.md"]
    assert result["blocked"] == {"draw": ["power"], "pcb": ["draw"]}
    assert result["changes"]["modified"] == ["spec.md"]
    run("task", "update", tmp_path, "pcb", "--status", "done", code=2)
    run("task", "update", tmp_path, "power", "--evidence", "spec.md")
    assert run("continue", tmp_path)["task"]["id"] == "pcb"
    assert run("continue", tmp_path, "--task", "draw")["task"]["note"] == "手册已核对"
    run("task", "update", tmp_path, "pcb", "--status", "done")
    assert run("continue", tmp_path)["task"] is None
    (tmp_path / "architecture.md").write_text("修改接口", encoding="utf-8")
    final = run("continue", tmp_path)
    assert final["baseline_task"] == "pcb" and final["changes"]["modified"] == ["architecture.md"]


def test_legacy_pending(tmp_path: Path) -> None:
    """旧版待办和任务元数据与实测指纹兼容，新增和删除原生文件可追踪。

    Args:
        tmp_path: 模拟已有的产品工程。
    """
    initialize(tmp_path, "legacy")
    (tmp_path / "architecture.md").unlink()
    product = tmp_path / "product.json"
    product.write_text(json.dumps({"name": "legacy", "pending": ["旧待办"]}), encoding="utf-8")
    before = product.read_bytes()
    initial = run("continue", tmp_path, "--check", code=2)
    assert initial["pending"] == ["旧待办"] and initial["task"] is None
    assert initial["checks"]["erc"]["status"] == "missing"
    assert not (tmp_path / "tasks").exists()
    revision = design_revision(tmp_path)
    (tmp_path / "hardware/editor.lck").touch()
    run("brainstorm", tmp_path, "idea", "新需求")
    run("task", "update", tmp_path, "idea", "--status", "blocked", "--next-step", "确认功耗")
    assert product.read_bytes() == before and design_revision(tmp_path) == revision
    board = tmp_path / "hardware/legacy.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    result = run("continue", tmp_path)
    assert result["ready"] == [] and result["task"]["next_step"] == "确认功耗"
    assert result["changes"]["added"] == ["hardware/legacy.kicad_pcb"]
    run("task", "update", tmp_path, "idea", "--status", "in_progress")
    board.unlink()
    assert run("continue", tmp_path)["changes"]["removed"] == ["hardware/legacy.kicad_pcb"]


def test_scoped_context_and_evidence(tmp_path: Path) -> None:
    """隔离未选任务和无关契约，核对上游证据失效与自检只读性。

    Args:
        tmp_path: 独立工程目录。
    """
    initialize(tmp_path, "scope", full=True)
    run("task", "create", tmp_path, "input", "电源条件")
    run("task", "update", tmp_path, "input", "--status", "done", "--evidence", "spec.md")
    run("task", "create", tmp_path, "other", "其他任务")
    run(
        "task",
        "create",
        tmp_path,
        "route",
        "电源布线",
        "--stage",
        "pcb",
        "--scope",
        "power",
        "--depends-on",
        "input",
    )
    (tmp_path / "tasks/other/plan.md").write_text("其他计划", encoding="utf-8")
    (tmp_path / "tasks/route/plan.md").write_text("实测启动电流", encoding="utf-8")
    (tmp_path / "contracts/cost.json").write_text("{", encoding="utf-8")
    (tmp_path / "spec.md").write_text("更新电源条件", encoding="utf-8")
    result = run("context", tmp_path, "--task", "route")
    assert set(result["contracts"]) == {"pinmap.json", "mechanical.json"}
    assert result["excerpts"] == {"tasks/route/plan.md": "实测启动电流"}
    assert result["changes"]["added"] == ["tasks/route/plan.md"]
    assert result["task"]["waiting_for"] == ["input"] and list(result["dependencies"]) == ["input"]
    assert {r["scope"] for r in result["rules"]} == {"all", "power"}
    assert result["skills"] == ["fabloom-pcb", "fabloom-review"]
    assert run("context", tmp_path, "--stage", "pinmux")["skills"] == [
        "fabloom-electrical",
        "fabloom-datasheet",
    ]
    assert run("context", tmp_path, "--stage", "emc")["skills"] == ["fabloom-pcb"]
    assert run("context", tmp_path, "--stage", "electrical")["missing"] == [
        "contracts/constraints.json"
    ]
    state = tmp_path / "tasks/route/task.json"
    before = state.read_bytes(), design_revision(tmp_path)
    check = run("stage-check", tmp_path, "--task", "route", code=2)
    assert check["checks"]["task"]["stale_evidence"] == {"input": ["spec.md"]}
    assert check["checks"]["layout"]["status"] == "missing"
    assert (state.read_bytes(), design_revision(tmp_path)) == before
    run("context", tmp_path, "--task", "../other", code=2)
    run("stage-check", tmp_path, "--stage", "typo", code=2)


def test_stage_baselines(tmp_path: Path) -> None:
    """没有基线时明确缺项，选择任务后区分无变化与新增交接资料。

    Args:
        tmp_path: 临时产品目录。
    """
    initialize(tmp_path, "planning")
    assert run("impact", tmp_path, code=2)["status"] == "missing"
    run("brainstorm", tmp_path, "ideas", "环境监测")
    assert run("impact", tmp_path)["status"] == "pass"
    result = run("stage-check", tmp_path, "--task", "ideas", code=2)
    assert result["checks"]["feasibility"] == run("feasibility", tmp_path, "ideas", code=2)
    (tmp_path / "tasks/ideas/plan.md").write_text("计划", encoding="utf-8")
    review = run("impact", tmp_path)["reviews"]["brainstorm"]
    assert review["command"][-2:] == ["--task", "ideas"]
    for key in ("electrical", "sourcing", "simulation", "manufacturing", "acceptance"):
        assert run("stage-check", tmp_path, "--stage", key, code=2)["status"] == "missing"


@pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad 原生网表和 DRC"
)
def test_native_copper_impact(product: Path) -> None:
    """核对 KiCad 铜图元变动对应的网络与采购位号，排除无关阶段。

    Args:
        product: 临时双端点 KiCad 工程。
    """
    # 0.18 mm 位于通用信号线范围内，但低于本工程的 0.20 mm 下限。
    settings = {"board": {"design_settings": {"rules": {"min_track_width": 0.2}}}}
    (product / "hardware/test.kicad_pro").write_text(json.dumps(settings), encoding="utf-8")
    snap = run("snapshot", product)["snapshot"]
    board = product / "hardware/test.kicad_pcb"
    board.write_bytes(board.read_bytes().replace(b"(width 0.2)", b"(width 0.18)"))
    report = run("impact", product, "--snapshot", snap)
    assert report["links"]["nets"] == ["/LINK"]
    assert report["links"]["pins"] == ["P1.1", "P2.1"]
    assert set(report["reviews"]) == {"pcb", "manufacturing"}
    checks = run("stage-check", product, "--stage", "pcb", code=1)["checks"]
    assert checks["connectivity"]["status"] == checks["mechanical"]["status"] == "pass"
    assert checks["layout"]["tracks"]["status"] == "pass"
    assert checks["layout"]["drc"]["status"] == "fail"
    assert any(item["type"] == "track_width" for item in checks["layout"]["drc"]["issues"])
    assert checks["visual"]["status"] == "missing"


@pytest.mark.skipif(
    not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad 原生 DRC"
)
def test_native_lesson(product: Path) -> None:
    """复验真实线宽修正，拦截仅放宽原生规则的变更。

    Args:
        product: 独立的双连接器 KiCad 工程。
    """
    settings = product / "hardware/test.kicad_pro"
    settings.write_text(
        json.dumps({"board": {"design_settings": {"rules": {"min_track_width": 0.2}}}})
    )
    board = product / "hardware/test.kicad_pcb"
    original = board.read_bytes()
    board.write_bytes(original.replace(b"(width 0.2)", b"(width 0.18)"))
    lesson = run("lesson", "capture", product, "--stage", "pcb", "--check", "layout.drc")
    assert any(issue["type"] == "track_width" for issue in lesson["before"]["result"]["issues"])
    verify = (
        "lesson",
        "verify",
        product,
        lesson["id"],
        "--cause",
        "线宽过窄",
        "--fix",
        "恢复到 0.20 mm",
    )
    previous = settings.read_bytes()
    settings.write_bytes(previous.replace(b"0.2", b"0.1"))
    assert "判据" in run(*verify, code=2)["message"]
    settings.write_bytes(previous)
    board.write_bytes(original)
    assert run(*verify)["after"]["result"]["errors"] == 0
    assert run("lesson", "list", product)["lessons"][0]["state"] == "verified"


def test_trial_lesson(tmp_path: Path) -> None:
    """实测复验跟踪同一样品的完整记录链，跨样品和损坏附件均不能发布。

    Args:
        tmp_path: 隔离的样品与实测记录目录。
    """
    root = tmp_path / "sensor"
    initialize(root)
    write_json(
        root / "qualification.json",
        {
            "checks": {
                "rail": {"description": "电压", "unit": "V", "minimum": 3, "maximum": 4},
                "boot": {
                    "description": "启动",
                    "unit": "bool",
                    "minimum": 1,
                    "maximum": 1,
                    "module": "firmware",
                },
            }
        },
    )
    report = tmp_path / "measurement.json"
    (tmp_path / "meter.txt").write_bytes(b"lab")
    trial = dict(
        revision=design_revision(root),
        lot="test",
        sample="s1",
        operator="测试员",
        measured_at="2025-01-01T00:00:00Z",
        conditions="启动",
        values={"rail": 2.0},
        evidence=["meter.txt"],
        review="核对",
        approved=True,
    )
    report.write_text(json.dumps(trial))
    first = run("record-trial", root, report, code=1)["record"]
    key = run("lesson", "capture", root, "--trial", first)["id"]
    trial.update(values={"rail": 3.2}, measured_at="2025-01-02T00:00:00Z")
    report.write_text(json.dumps(dict(trial, sample="s2")))
    run("record-trial", root, report)
    verify = ("lesson", "verify", root, key, "--cause", "夹具接触不良", "--fix", "清洁夹具")
    run(*verify, code=1)
    trial.update(previous=first, correction="清洁夹具")
    report.write_text(json.dumps(trial))
    second = run("record-trial", root, report)["record"]
    assert run(*verify)["after"]["result"]["record"] == second
    trial.update(previous=second, measured_at="2025-01-03T00:00:00Z", values={"rail": 2.5})
    report.write_text(json.dumps(trial))
    run("record-trial", root, report, code=1)
    assert run("continue", root)["lessons"][0]["state"] == "stale"
    run(*verify, code=1)
    (root / "audit/trials" / first / "files/meter.txt").write_bytes(b"broken")
    result = run(
        "lesson", "promote", root, key, "--workspace", tmp_path, "--advice", "先核对夹具", code=2
    )
    assert "证据" in result["message"]
    assert not (tmp_path / ".fabloom/learned").exists()
