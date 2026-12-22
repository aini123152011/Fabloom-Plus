"""以隔离工程覆盖模块发布、组合检查与跨工程复用。"""

import json
import os
import shutil
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from fabloom.cli import app
from fabloom.project import initialize, write_json


def run(*args: str | Path, code: int = 0) -> dict:
    """通过实际 CLI 调用并核对退出状态。

    Args:
        *args: 命令参数。
        code: 预期退出码，默认成功。

    Returns:
        解析后的 JSON 报告。
    """
    result = CliRunner().invoke(app, list(map(str, args)), catch_exceptions=False)
    assert result.exit_code == code, result.stdout
    return json.loads(result.stdout)


def module(key: str, port: dict) -> dict:
    """生成可核对的模块定义。

    Args:
        key: 带版本的模块标识。
        port: 单网接口约束。

    Returns:
        供发布的定义。
    """
    return dict(
        key=key,
        title="电源端点",
        tags=["supply"],
        drawing="drawing.json",
        ports={"/LINK": port},
        width_mm=8,
        height_mm=6,
        layout=["接口靠近板边"],
    )


def instance(block: str, index: int) -> dict:
    """构造同网但位号不同的实例。

    Args:
        block: 计划中的模块名称。
        index: 实例序号，从零开始。

    Returns:
        带位号映射的实例。
    """
    return dict(
        block=block,
        offset=[0, index * 25.4],
        refs={"P1": f"P{index * 2 + 1}", "P2": f"P{index * 2 + 2}"},
        nets={"/LINK": "/LINK"},
    )


@pytest.mark.skipif(not shutil.which(os.getenv("KICAD_CLI", "kicad-cli")), reason="需要 KiCad")
def test_native_module(product: Path, tmp_path: Path) -> None:
    """从原生 KiCad 工程发布只含一个实体引脚的子电路，再组合回读。

    Args:
        product: 含两个器件的原生来源工程。
        tmp_path: 隔离工作区。
    """
    target = tmp_path / "other"
    initialize(target, "test")
    original = json.loads((product / "drawing.json").read_bytes())
    plan: dict = {"modules": {}, "instances": []}
    for i, direction in enumerate(("out", "in")):
        ref = f"P{i + 1}"
        block = f"pin{i}"
        fragment = dict(
            original,
            parts=[original["parts"][i]],
            wires=[[f"{ref}.1", [63.5, 50.8]]],
            labels={"LINK": [63.5, 50.8]},
            nets={"/LINK": [f"{ref}.1"]},
        )
        write_json(product / f"{block}.json", fragment)
        spec = module(f"{block}@1.0.0", dict(kind="uart", direction=direction, voltage_v=[3, 3.6]))
        spec["drawing"] = f"{block}.json"
        path = product / f"{block}-spec.json"
        write_json(path, spec)
        published = run("module", "publish", product, path, "--workspace", tmp_path)
        assert published["state"] == "native_checked" and published["created"]
        assert not run("module", "publish", product, path)["created"]
        plan["modules"][block] = spec["key"]
        plan["instances"].append(dict(block=block, refs={ref: ref}, nets={"/LINK": "/LINK"}))
    assert len(run("module", "list", target, "--query", "UART")["modules"]) == 2
    nested = tmp_path / "nested"
    (nested / ".fabloom/modules").mkdir(parents=True)
    nested_plan = nested / "assembly.json"
    write_json(nested_plan, plan)
    run("compose", nested_plan, code=2)
    assert run("compose", nested_plan, "--project", target)["assembly"]["status"] == "pass"
    assert len(run("context", target, "--stage", "brainstorm")["modules"]) == 2
    assembly = target / "assembly.json"
    write_json(assembly, plan)
    report = run("compose", assembly, "--output", target / "expanded")
    assert report["drawing"]["nets"] == original["nets"]
    assert report["assembly"]["status"] == "pass"
    sheet = product / "hardware/test.kicad_sch"
    original_sheet = sheet.read_bytes()

    def change_source(*args: object) -> dict:
        """模拟编辑器核验期间有人修改模块来源工程。

        Args:
            *args: 原生回读参数。

        Returns:
            模拟通过的原生检查。
        """
        sheet.write_bytes(original_sheet + b"\n")
        return {"status": "pass"}

    with patch("fabloom.design.generate.check_drawing", side_effect=change_source):
        result = run("draw", target, nested_plan, "--source", product / "hardware", code=2)
        assert "发生变化" in result["message"] and not list((target / "hardware").iterdir())
    sheet.write_bytes(original_sheet)
    assert (
        run("draw", target, nested_plan, "--source", product / "hardware")["erc"]["status"]
        == "pass"
    )
    run("compose", assembly, "--output", target / "expanded", code=2)
    changed = product / "hardware/test.kicad_sch"
    changed.write_bytes(changed.read_bytes() + b"\n")
    assert run("module", "list", target)["modules"][0]["state"] == "stale"
    result = run("compose", assembly, "--output", target / "expired", code=1)
    assert "过期" in result["assembly"]["issues"][0] and not (target / "expired").exists()


@pytest.fixture
def setup_library(product: Path, tmp_path: Path) -> Path:
    """发布两种电源模板，共用两项带上料费的测试料号。

    Args:
        product: 仅使用其绘图和采购资料。
        tmp_path: 独立工作区。

    Returns:
        新产品目录。
    """
    catalog = product / "sourcing.json"
    data = json.loads(catalog.read_bytes())
    data["currency"] = "CNY"
    for offer in data["offers"].values():
        offer.update(tiers={"1": "0.1", "10": "0.05"}, multiple=5, setup="2", library="extended")
    catalog.write_text(json.dumps(data))
    for key, direction, peak in [("load", "in", 60), ("supply", "out", 100)]:
        spec = module(
            f"{key}@1.0.0",
            dict(kind="power", direction=direction, voltage_v=[3, 3.6], peak_ma=peak),
        )
        path = product / f"{key}.json"
        write_json(path, spec)
        assert (
            run("module", "publish", product, path, "--workspace", tmp_path, "--reference")["state"]
            == "reference"
        )
    root = tmp_path / "target"
    initialize(root)
    return root


def test_route_assembly(setup_library: Path) -> None:
    """跨实例合并批量、上料费、空间和电流，排除过载的路线。

    Args:
        setup_library: 隔离的目标产品。
    """
    root = setup_library
    run("brainstorm", root, "idea", "测试电流预算")
    write_json(
        root / "contracts/cost.json",
        dict(currency="CNY", bom_per_board="1", batches={"5": {"extras": {"pcb": 3}}}),
    )
    write_json(root / "contracts/mechanical.json", dict(width_mm=18, height_mm=12))
    folder = root / "tasks/idea"
    loads = [instance("load", i) for i in range(2)]
    plan = dict(modules={"load": "load@1.0.0"}, instances=loads, external=["/LINK"])
    write_json(folder / "loads.json", plan)
    power = instance("supply", 2)
    power["row"] = 1
    overloaded = dict(
        modules={"load": "load@1.0.0", "supply": "supply@1.0.0"}, instances=[*loads, power]
    )
    write_json(folder / "bad.json", overloaded)
    draft = dict(
        must_have=["采样"],
        acceptance=["连续工作一小时"],
        limits=dict(supply_v=3.3, peak_ma=150),
        routes={
            name: dict(solution=name, features=["采样"], assembly=f"tasks/idea/{name}.json")
            for name in ("bad", "loads")
        },
    )
    (folder / "proposal.json").write_text(json.dumps(draft))
    report = run("feasibility", root, "idea")
    assert report["recommended"] == "loads" and report["status"] == "manual_review"
    bad = report["routes"]["bad"]
    assert bad["status"] == "fail" and any("20 mA" in issue for issue in bad["issues"])
    assert bad["assembly"]["demand"]["height_mm"] == "12"
    good = report["routes"]["loads"]
    assert good["margins"]["peak_ma"] == "30" and Decimal(good["margins"]["width_mm"]) == 2
    assert good["cost"]["known_setup"] == "4" and good["cost"]["total"] == "8.00"
    assert good["cost"]["lines"][0]["refs"] == ["P1", "P3"]
    assert good["cost"]["lines"][0]["tier"] == 10
    cost = run("compose", folder / "loads.json", "--project", root)["cost"]
    assert cost["total"] == good["cost"]["total"]
    assert (
        run("stage-check", root, "--task", "idea")["checks"]["feasibility"]["recommended"]
        == "loads"
    )


def test_module_identity(setup_library: Path, product: Path, tmp_path: Path) -> None:
    """同版本拒绝覆盖，工作区隔离，损坏的资产被跳过并阻止组合。

    Args:
        setup_library: 独立目标产品。
        product: 来源产品。
        tmp_path: 工作区根目录。
    """
    spec = product / "load.json"
    data = json.loads(spec.read_bytes())
    data["width_mm"] = 9
    spec.write_text(json.dumps(data))
    assert "递增版本" in run("module", "publish", product, spec, "--reference", code=2)["message"]
    data["key"] = "../bad@1.0.0"
    spec.write_text(json.dumps(data))
    run("module", "publish", product, spec, "--reference", code=2)
    nested = tmp_path / "nested"
    (nested / ".fabloom/learned").mkdir(parents=True)
    assert not run("module", "list", nested)["modules"]
    path = tmp_path / ".fabloom/modules/load@1.0.0.json"
    value = json.loads(path.read_bytes())
    value["record"]["spec"]["width_mm"] = 1
    path.write_text(json.dumps(value))
    result = run("module", "list", setup_library)
    assert len(result["modules"]) == 1 and result["module_warnings"]
    plan = setup_library / "bad.json"
    write_json(
        plan,
        dict(modules={"load": "load@1.0.0"}, instances=[instance("load", 0)], external=["/LINK"]),
    )
    assert "摘要" in run("compose", plan, code=2)["message"]


@pytest.mark.parametrize(
    ("kind", "direction", "voltage", "issue"),
    [
        ("uart", "in", [3, 4], "类型"),
        ("power", "out", [3, 3.6], "方向"),
        ("power", "in", [3.2, 3.5], "电压"),
    ],
)
def test_incompatible_modules(
    setup_library: Path, product: Path, kind: str, direction: str, voltage: list, issue: str
) -> None:
    """防止模块互连时类型、驱动方向和保证电压范围不一致。

    Args:
        setup_library: 独立目标工程。
        product: 来源工程。
        kind: 接口类型。
        direction: 接口方向。
        voltage: 端口电压范围，单位 V。
        issue: 预期拒绝原因。
    """
    port = dict(kind=kind, direction=direction, voltage_v=voltage)
    if kind == "power":
        port["peak_ma"] = 10
    write_json(product / "other.json", module("other@1.0.0", port))
    run("module", "publish", product, product / "other.json", "--reference")
    path = setup_library / "pair.json"
    write_json(
        path,
        dict(
            modules={"supply": "supply@1.0.0", "other": "other@1.0.0"},
            instances=[instance("supply", 0), instance("other", 1)],
        ),
    )
    result = run("compose", path, code=1)
    assert any(issue in reason for reason in result["assembly"]["issues"])


def test_internal_network_and_quote_conflicts(setup_library: Path, product: Path) -> None:
    """保护模块内部网并拒绝用同料号、同时间的不同单价覆盖已有报价。

    Args:
        setup_library: 独立目标工程。
        product: 原始模板所在的产品。
    """
    sheet = product / "drawing.json"
    drawing = json.loads(sheet.read_bytes())
    drawing["wires"].append(["P1.2", "P2.2"])
    drawing["nets"]["/SENSE"] = ["P1.2", "P2.2"]
    drawing["labels"]["SENSE"] = [50.8, 53.34]
    sheet.write_text(json.dumps(drawing))
    spec = module("sense@1.0.0", dict(kind="power", direction="in", voltage_v=[3, 4], peak_ma=10))
    path = product / "sense.json"
    write_json(path, spec)
    run("module", "publish", product, path, "--reference")
    items = [instance("sense", i) for i in range(2)]
    for item in items:
        item["nets"]["/SENSE"] = "/SENSE"
    plan = dict(modules={"sense": spec["key"]}, instances=items, external=["/LINK"])
    assembly = setup_library / "sensors.json"
    write_json(assembly, plan)
    assert "内部网络" in run("compose", assembly, code=1)["assembly"]["issues"][0]
    items[1]["nets"]["/SENSE"] = "/SENSE2"
    assembly.write_text(json.dumps(plan))
    assert len(run("compose", assembly)["drawing"]["nets"]) == 3
    source = product / "sourcing.json"
    catalog = json.loads(source.read_bytes())
    catalog["offers"]["C1"]["tiers"]["1"] = "0.9"
    source.write_text(json.dumps(catalog))
    spec["key"] = "sense@1.0.1"
    path.write_text(json.dumps(spec))
    run("module", "publish", product, path, "--reference")
    items[1]["block"] = "updated"
    plan["modules"]["updated"] = spec["key"]
    assembly.write_text(json.dumps(plan))
    assert "报价冲突" in run("compose", assembly, code=2)["message"]
