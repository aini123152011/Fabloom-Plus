"""用专业版原生文本、网表及导出文件贯通检查、制造和验收命令。"""

import json
import subprocess
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import pytest
from typer.testing import CliRunner

from fabloom.cli import app
from fabloom.project import fingerprints, initialize


def _run(*args: str | Path, code: int = 0) -> dict:
    """执行命令并检查退出码。

    Args:
        *args: 命令及参数。
        code: 预期退出码，默认成功。

    Returns:
        标准输出的 JSON 数据。
    """
    result = CliRunner().invoke(app, list(map(str, args)), catch_exceptions=False)
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def _report(project: Path, path: Path, code: int) -> dict:
    """读取用户实际看到的离线审查数据。

    Args:
        project: 产品工程。
        path: 新建报告的输出位置。
        code: 预期退出码。

    Returns:
        嵌入 HTML 的 JSON。
    """
    _run("report", project, path, code=code)
    html = path.read_text(encoding="utf8")
    return json.loads(html.split('id="data">', 1)[1].split("</script>", 1)[0])


@pytest.fixture
def easy_board(tmp_path: Path) -> Path:
    """生成同网焊盘间距为 400 mil 的专业版双层板。

    Args:
        tmp_path: 隔离的工作目录。

    Returns:
        包含原生文件、报价和验收判据的测试产品。
    """
    root = tmp_path / "demo"
    initialize(root, eda="easyeda")
    parts = {"U1": "C1", "D1": "C2"}
    page = {
        "project": "demo",
        "document": "sheet",
        "board": "board",
        "components": parts,
        "pins": {f"{ref}.1": "DATA" for ref in parts},
    }
    (root / "contracts/easyeda.json").write_text(json.dumps(page))
    netlist = {}
    offers = {}
    for kind, uid, filename in [("SCH_PAGE", "sheet", "P1.esch2"), ("PCB", "board", "PCB1.epcb2")]:
        rows = [("DOCHEAD", "doc", {"docType": kind, "uuid": uid})]
        for ref, code in parts.items():
            props = {
                "Designator": ref,
                "Unique ID": ref,
                "Manufacturer": "Vendor",
                "Manufacturer Part": ref + "-IC",
                "Supplier Part": code,
                "Supplier Footprint": "QFN",
                "Footprint": "foot",
            }
            rows.append(
                (
                    "COMPONENT",
                    ref,
                    {"x": 100 if ref == "U1" else 500, "y": 100, "angle": 0, "layerId": 1},
                )
            )
            rows.extend(
                ("ATTR", ref + k, {"parentId": ref, "key": k, "value": v}) for k, v in props.items()
            )
            if kind == "PCB":
                rows.append(
                    ("PAD_NET", json.dumps(["PAD_NET", ref, "1", "pad"]), {"padNet": "DATA"})
                )
            else:
                netlist[ref] = {"props": props, "pinInfoMap": {"1": {"number": "1", "net": "DATA"}}}
                offers[code] = {
                    "manufacturer": "Vendor",
                    "mpn": ref + "-IC",
                    "refs": [ref],
                    "library": "basic",
                    "stock": 50,
                    "tiers": {"1": "1.00"},
                    "verified": True,
                    "source": "fixture",
                }
        if kind == "PCB":
            rows.extend(
                [
                    ("LAYER", "top", {"layerId": 1, "layerType": "TOP", "use": True}),
                    ("LAYER", "bottom", {"layerId": 2, "layerType": "BOTTOM", "use": True}),
                    ("POLY", "outline", {"layerId": 11, "path": ["R", 0, 400, 800, 400, 0, 0]}),
                    (
                        "LINE",
                        "signal",
                        {
                            "netName": "DATA",
                            "layerId": 1,
                            "startX": 100,
                            "endX": 500,
                            "startY": 100,
                            "endY": 100,
                        },
                    ),
                    ("DOCHEAD", "foot", {"docType": "FOOTPRINT", "uuid": "foot"}),
                    ("PAD", "pad", {"centerX": 0, "centerY": 0, "num": "1"}),
                ]
            )
        text = "\n".join(
            json.dumps({"type": kind_id, "id": key}) + "||" + json.dumps(row) + "|"
            for kind_id, key, row in rows
        )
        (root / "hardware" / filename).write_text(text, encoding="utf8")
    (root / "hardware/demo.enet").write_text(
        json.dumps({"version": "2.0.0", "components": netlist})
    )
    evidence = {
        "files": fingerprints(root),
        "erc": [],
        "drc": {"state": "passed", "totalCount": 0, "failedItems": 0, "violations": []},
        "ratlines": {"items": [], "hasMore": False},
    }
    (root / "audit/easyeda.json").write_text(json.dumps(evidence))
    catalog = {
        "captured": "2025-01-01T00:00:00Z",
        "currency": "CNY",
        "assumptions": "fixture",
        "offers": offers,
    }
    (root / "sourcing.json").write_text(json.dumps(catalog))
    plan = {
        "checks": {"power": {"description": "fixture", "unit": "V", "minimum": 3, "maximum": 4}}
    }
    (root / "qualification.json").write_text(json.dumps(plan))
    return root


def test_continue_checks(easy_board: Path) -> None:
    """恢复时重新核对专业版报告与手工改动的板图。

    Args:
        easy_board: 原生检查报告有效的独立产品。
    """
    _run("task", "create", easy_board, "check", "复查板面")
    before = _run("continue", easy_board, "--check")
    assert before["checks"]["drc"]["status"] == "pass"
    path = easy_board / "hardware/PCB1.epcb2"
    path.write_bytes(path.read_bytes() + b"\n")
    after = _run("continue", easy_board, "--check", code=2)
    assert after["changes"]["modified"] == ["hardware/PCB1.epcb2"]
    assert after["checks"]["drc"]["status"] == "missing"


def test_routing_evidence(easy_board: Path, tmp_path: Path) -> None:
    """跨命令核对焊盘量测和未标准化的走线数据。

    Args:
        easy_board: 专业版测试工程。
        tmp_path: 离线报告目录。
    """
    constraints = easy_board / "contracts/constraints.json"
    placement = {"kind": "esd", "pins": ["U1.1", "D1.1"], "distance_mm": 2, "evidence": "limit"}
    routing = {
        "placement": [placement],
        "returns": [{"net": "DATA", "layer": "F.Cu", "plane": "B.Cu", "evidence": "plane"}],
    }
    constraints.write_text(json.dumps({"routing": routing}))
    detail = _run("constraints", easy_board, "--scope", "routing", code=1)
    assert any("esd" in issue for issue in detail["issues"])
    assert detail["missing"]
    assert detail["results"][0]["distance_mm"] == pytest.approx(10.16)
    assert _run("layout", easy_board, code=1)["constraints"] == detail
    checks = _run("assess", easy_board, code=1)["checks"]
    assert checks["layout"]["constraints"] == detail
    assert _report(easy_board, tmp_path / "fail.html", 1)["assessment"]["checks"] == checks
    placement["distance_mm"] = 12
    constraints.write_text(json.dumps({"routing": routing}))
    missing = _run("layout", easy_board, code=2)["constraints"]
    assert not missing["issues"] and any("几何" in msg for msg in missing["missing"])


def test_cost_selection(easy_board: Path, tmp_path: Path) -> None:
    """按同一成本目标筛选替代方案，超支的基准仍能用于计算节省额。

    Args:
        easy_board: 专业版测试工程。
        tmp_path: 存放备选清单的目录。
    """
    plan = {"currency": "CNY", "bom_per_board": "1.60", "self_assembly": True}
    (easy_board / "contracts/cost.json").write_text(json.dumps(plan))
    assert _run("context", easy_board)["contracts"]["cost.json"] == plan
    result = _run("cost", easy_board, "--also", "10", "--also", "5", code=1)
    assert [batch["quantity"] for batch in result["batches"]] == [5, 10]
    assert result["batches"][0]["budget"]["bom_per_board"]["remaining"] == "-0.40"
    trial = _run("cost", easy_board, "--bom-budget", "2", "--no-self-assembly")
    assert trial["status"] == "pass" and not trial["self_assembly"]
    catalog = json.loads((easy_board / "sourcing.json").read_bytes())
    offer = dict(catalog["offers"]["C1"], refs=[], mpn="new", library="extended", tiers={1: "0.50"})
    option = dict(
        replaces="C1", offer=offer, footprint="QFN", pinout="fixture", electrical="fixture"
    )
    options = {
        "captured": catalog["captured"],
        "currency": "CNY",
        "candidates": {"C3": option, "C4": dict(option, pinout=None)},
    }
    path = tmp_path / "offers.json"
    path.write_text(json.dumps(options))
    comparison = _run("compare-parts", easy_board, path)
    assert comparison["recommendation"] == "C3" and comparison["ranking"] == ["C3"]
    assert comparison["alternatives"]["C3"]["batch_saving"] == "2.50"
    assert comparison["alternatives"]["C4"]["status"] == "manual_review"
    rejected = _run("compare-parts", easy_board, path, "--bom-budget", "1.49", code=1)
    assert not rejected["ranking"] and rejected["recommendation"] is None


def test_optimize_cost(easy_board: Path, tmp_path: Path) -> None:
    """核对目标、包装折扣、模块分摊和合格候选的偏好排序。

    Args:
        easy_board: 临时专业版原生工程。
        tmp_path: 存放候选报价的目录。
    """
    path = easy_board / "sourcing.json"
    data = json.loads(path.read_bytes())
    original = data["offers"]["C1"]
    original.update(tiers={1: "1.00", 7: "0.80", 10: "0.40", 100: "0.01"}, multiple=2)
    path.write_text(json.dumps(data))
    assert _run("optimize-cost", easy_board, code=2)["status"] == "missing"
    report = _run("optimize-cost", easy_board, "--target", "1.60", code=1)
    assert report["gap_per_board"] == "0.40"
    item = report["opportunities"][0]
    assert item["required_cut_percent"] == "40.00"
    breaks = item["price_breaks"]
    assert [row["buy"] for row in breaks] == [8, 10, 100]
    assert [row["saves_money"] for row in breaks] == [False, True, False]
    assert breaks[1]["batch_saving"] == "2.00" and breaks[2]["shortage"] == 50
    option = dict(replaces="C1", footprint="QFN", pinout="已查", electrical="已查")
    offer = dict(original, mpn="replacement", tiers={1: "0.98"}, stock=6, refs=[])
    options = dict(
        captured=data["captured"], currency="CNY", candidates={"C3": dict(option, offer=offer)}
    )
    alternative = tmp_path / "candidates.json"
    alternative.write_text(json.dumps(options))
    args = ("optimize-cost", easy_board, "--target", "2.00", "--alternatives", alternative)
    assert _run(*args)["recommendation"] == "baseline"
    assert _run(*args, "--mode", "economy")["recommendation"] == "C3"
    performance = _run(*args, "--mode", "performance")
    assert performance["status"] == "manual_review" and performance["recommendation"] is None
    plan = {
        "currency": "CNY",
        "bom_per_board": "2.20",
        "modules": {"control": {"refs": ["U1"], "share_percent": 45}},
    }
    contract = easy_board / "contracts/cost.json"
    contract.write_text(json.dumps(plan))
    comparison = _run("optimize-cost", easy_board, "--alternatives", alternative)
    assert comparison["recommendation"] == "C3"
    assert comparison["baseline"]["budget"]["module:control"]["remaining"] == "-0.01"
    plan["modules"]["audio"] = plan["modules"]["control"]
    contract.write_text(json.dumps(plan))
    assert "重复" in _run("cost", easy_board, code=2)["message"]


def test_revision_cost(easy_board: Path, tmp_path: Path) -> None:
    """使用相同板数复算两份网表，区分材料调价、整批费用和缺价。

    Args:
        easy_board: 测试用当前工程。
        tmp_path: 存放旧版副本的独立目录。
    """
    from shutil import copytree

    old = copytree(easy_board, tmp_path / "older" / "demo")
    path = easy_board / "sourcing.json"
    data = json.loads(path.read_bytes())
    data["offers"]["C1"]["tiers"] = {1: "0.50"}
    path.write_text(json.dumps(data))
    plan = {"currency": "CNY", "batches": {5: {"extras": {"pcb": "2.00"}}}}
    (easy_board / "contracts/cost.json").write_text(json.dumps(plan))
    args = ("cost", easy_board, "--previous", old)
    changes = _run(*args)["changes"]
    assert changes["total_delta"] == "-0.50"
    assert changes["lines"]["C1"]["unit"] == {"before": "1.00", "after": "0.50"}
    assert changes["conditions"]["extras"]["after"] == {"pcb": "2.00"}
    data["offers"]["C1"]["tiers"] = {}
    path.write_text(json.dumps(data))
    assert _run(*args, code=2)["changes"]["total_delta"] is None


def test_online_comparison_and_pcb(easy_board: Path, tmp_path: Path) -> None:
    """同批询价后重新计算基准与备选，避免制板费用重复累加。

    Args:
        easy_board: 临时专业版原生工程。
        tmp_path: 存放候选报价的目录。
    """
    from fabloom.sourcing.providers import QuoteBatch

    path = easy_board / "sourcing.json"
    saved = path.read_bytes()
    data = json.loads(saved)
    offer = dict(data["offers"]["C1"], refs=[], mpn="new", tiers={1: "15"})
    option = dict(replaces="C1", offer=offer, footprint="QFN", pinout="已查", electrical="已查")
    alternatives = tmp_path / "candidates.json"
    alternatives.write_text(
        json.dumps(dict(currency="CNY", captured="2025-01-03T00:00:00Z", candidates={"C3": option}))
    )
    batch = QuoteBatch.model_validate(
        {
            "captured": "2025-02-01T00:00:00Z",
            "provider": "lcsc",
            "traces": [],
            "parts": {
                code: {
                    "mpn": mpn,
                    "manufacturer": "Vendor",
                    "source": "fixture",
                    "tiers": {1: price},
                    "warehouses": {"gd": 20, "js": 0},
                }
                for code, mpn, price in [
                    ("C1", "U1-IC", "1.20"),
                    ("C2", "D1-IC", "1.00"),
                    ("C3", "new", "0.50"),
                ]
            },
        }
    )
    with patch("fabloom.sourcing.optimization.query_prices", return_value=(batch, False)) as query:
        result = _run(
            "optimize-cost",
            easy_board,
            "--online",
            "--target",
            "1.7",
            "--alternatives",
            alternatives,
        )
    assert query.call_count == 1 and set(query.call_args.args[0]) == {"C1", "C2", "C3"}
    assert (
        result["recommendation"] == "C3" and result["alternatives"]["C3"]["batch_saving"] == "3.50"
    )
    assert path.read_bytes() == saved
    quote = {"total": "32.00", "quantity": 5, "charges": {"projectMoney": 10}}
    with patch("fabloom.sourcing.cost.pcb_price", return_value=quote):
        args = ("cost", easy_board, "--pcb-spec", tmp_path / "spec.json")
        assert _run(*args)["total"] == "42.00"
        assert "板数" in _run(*args, "--quantity", "10", code=2)["message"]
        plan = {"currency": "CNY", "batches": {5: {"extras": {"pcb": "20"}}}}
        (easy_board / "contracts/cost.json").write_text(json.dumps(plan))
        assert "extras.pcb" in _run(*args, code=2)["message"]


@pytest.fixture
def easy_export(tmp_path: Path) -> Path:
    """准备与测试工程对应的专业版制造资料。

    Args:
        tmp_path: 官方格式导出目录的父目录。

    Returns:
        含物料表、贴片坐标与制造层的目录。
    """
    export = tmp_path / "export"
    export.mkdir()
    bom = "Quantity,Designator,Supplier Part,Manufacturer Part,Footprint\n1,U1,C1,U1-IC,QFN\n1,D1,C2,D1-IC,QFN\n"
    cpl = "Designator\tMid X\tMid Y\tLayer\tRotation\tFootprint\nU1\t2.54mm\t2.54mm\tT\t0\tQFN\nD1\t12.70mm\t2.54mm\tT\t0\tQFN\n"
    (export / "bom.csv").write_text(bom, encoding="utf-8-sig")
    (export / "cpl.csv").write_text(cpl, encoding="utf-16")
    with ZipFile(export / "gerber.zip", "w") as archive:
        for ext in ("GTL", "GBL", "GTS", "GBS", "GKO"):
            archive.writestr(f"layer.{ext}", "%FSLAX45Y45*%\nM02*")
        archive.writestr("drill.DRL", ";TYPE=PLATED\nM48\nM30")
    return export


def test_release_budget(easy_board: Path, easy_export: Path, tmp_path: Path) -> None:
    """验证超支拦截、待询费用、复核重算和报价与制造清单一致性。

    Args:
        easy_board: 专业版测试工程。
        easy_export: 官方格式的导出目录。
        tmp_path: 离线报告的输出目录。
    """
    contract = easy_board / "contracts/cost.json"
    batch = {"limit": "13.99", "extras": {"pcb": "2", "shipping": None}}
    plan = {"currency": "CNY", "loss_percent": "10", "batches": {"5": batch}}
    contract.write_text(json.dumps(plan))
    package = easy_board / "production"
    args = ("manufacture", easy_board, package, "--easyeda-export", easy_export)
    blocked = _run(*args, code=2)
    assert "超出预算 0.01" in blocked["message"] and not package.exists()
    batch["limit"] = "20"
    contract.write_text(json.dumps(plan))
    cost = _run(*args)["cost"]
    assert cost["known_total"] == "14.00" and cost["total"] is None
    assert cost["budget"]["batch_total"]["status"] == "missing"
    verification = _run("verify-release", easy_board, package)
    assert verification["cost"] == cost and "shipping 整批费用" in verification["manual_review"]
    report = _report(easy_board, tmp_path / "cost.html", 2)["assessment"]
    assert report["checks"]["production"]["cost"] == cost
    assert "shipping 整批费用" in report["missing"]
    batch["limit"] = "13"
    contract.write_text(json.dumps(plan))
    stale = _run("verify-release", easy_board, package, code=1)
    assert stale["cost"]["budget"]["batch_total"]["status"] == "fail"
    assert any("contracts" in item for item in stale["issues"])


def test_release_review(easy_board: Path, tmp_path: Path, easy_export: Path) -> None:
    """验证制造资料复验、待核项签认、报告装配坐标和失效条件。

    Args:
        easy_board: 专业版测试工程。
        tmp_path: 签认和报告目录。
        easy_export: 官方格式的导出目录。
    """
    package = easy_board / "production"
    export = easy_export
    bom = (export / "bom.csv").read_text(encoding="utf-8-sig")
    _run("manufacture", easy_board, package, "--easyeda-export", export)
    verification = _run("verify-release", easy_board, package)
    assert verification["data_status"] == "pass" and verification["status"] == "manual_review"
    pending = _report(easy_board, tmp_path / "review.html", 2)
    assert len(pending["parts"]) == 2 and not pending["assessment"]["reviewed_checks"]
    parts = {item["ref"]: item for item in pending["parts"]}
    assert parts["U1"]["at"] == pytest.approx([2.54, 7.62])
    assert parts["D1"]["pads"][0] == pytest.approx([12.7, 7.62])
    trial = tmp_path / "trial.json"
    (tmp_path / "readings.txt").write_text("3.3 V")
    data = {
        "lot": "test",
        "sample": "a",
        "revision": pending["assessment"]["revision"],
        "operator": "fixture",
        "measured_at": "2025-01-02T00:00:00Z",
        "conditions": "fixture",
        "values": {"power": 3.3},
        "evidence": ["readings.txt"],
        "review": "fixture",
        "approved": True,
    }
    trial.write_text(json.dumps(data))
    _run("record-trial", easy_board, trial)
    approved = _run("assess", easy_board)
    assert approved["status"] == "pass" and "production" in approved["reviewed_checks"]
    assert approved["checks"]["production"] == verification
    evidence = easy_board / "audit/easyeda.json"
    original = evidence.read_bytes()
    evidence.unlink()
    missing = _report(easy_board, tmp_path / "missing.html", 2)
    assert missing["assessment"]["checks"]["production"]["data_status"] == "missing"
    assert not missing["parts"] and "production" not in missing["assessment"]["reviewed_checks"]
    evidence.write_bytes(original)
    (package / "bom.csv").write_text(bom.replace("C1", "C3"), encoding="utf-8-sig")
    failed = _report(easy_board, tmp_path / "wrong.html", 1)
    assert failed["assessment"]["checks"]["production"]["data_status"] == "fail"
    assert not failed["parts"] and failed["assessment"]["stale"]

    # 原始导出缺少 GTP。声明开窗后，同一组文件必须在发布前被拒绝。
    window = {"dx_mm": 0, "dy_mm": 0, "width_mm": 1, "height_mm": 0.5}
    contract = {
        "width_mm": 20.32,
        "height_mm": 10.16,
        "anchors": {"U1": {"x_mm": 2.54, "y_mm": 7.62}},
        "stencil": {"U1": {"width_mm": 2, "height_mm": 2, "openings": [window]}},
    }
    (easy_board / "contracts/mechanical.json").write_text(json.dumps(contract))
    rejected = tmp_path / "missing-paste"
    result = _run("manufacture", easy_board, rejected, "--easyeda-export", export, code=2)
    assert ".gtp" in result["message"] and not rejected.exists()


def test_visual_revision(easy_board: Path, tmp_path: Path, tiny_png: bytes) -> None:
    """验证手工图面登记、跨目录迁移、过期及越界图片的处理。

    Args:
        easy_board: 专业版测试工程。
        tmp_path: 审查输出目录。
        tiny_png: 手工导出的测试图。
    """
    image = easy_board / "audit/schematic.png"
    image.write_bytes(tiny_png)
    before = _run("assess", easy_board, code=2)["revision"]
    assert "manifest" not in _run("render", easy_board)
    record = _run("render", easy_board, "--confirm-export")
    manifest = Path(record["manifest"])
    original = json.loads(manifest.read_bytes())
    verified = _report(easy_board, tmp_path / "full.html", 2)
    assert verified["assessment"]["revision"] == before
    assert verified["visuals"][0]["src"].startswith("data:image/png;base64,")
    image.write_bytes(tiny_png + b"changed")
    assert not _report(easy_board, tmp_path / "changed.html", 2)["visuals"]
    image.write_bytes(tiny_png)
    (tmp_path / "other.png").write_bytes(tiny_png)
    altered = json.loads(manifest.read_bytes())
    altered["images"][0]["path"] = "../other.png"
    for label, content in [
        ("outside", json.dumps(altered)),
        ("wrong-side", json.dumps(dict(original, side="front"))),
        ("broken", "{"),
    ]:
        manifest.write_text(content)
        rejected = _report(easy_board, tmp_path / f"{label}.html", 2)
        assert rejected["visual_warnings"] and not rejected["visuals"]
    manifest.write_text(json.dumps(original))
    moved = easy_board.rename(tmp_path / "moved")
    assert len(_report(moved, tmp_path / "moved.html", 2)["visuals"]) == 1
    with (moved / "hardware/P1.esch2").open("a", encoding="utf8") as stream:
        stream.write("\n")
    _run("render", moved)
    stale = _report(moved, tmp_path / "stale.html", 2)
    assert not stale["visuals"] and stale["visual_warnings"]


@pytest.mark.parametrize("command", ["validate", "layout"])
def test_changed_contract(easy_board: Path, command: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """独立命令拒绝检查途中改变的契约，下一轮按新契约检查。

    Args:
        easy_board: 带真实引脚与焊盘的专业版测试工程。
        command: 待验证的独立命令。
        monkeypatch: 在原生记录回读结束后改写契约。
    """
    from fabloom.adapters.easyeda import backend

    path = easy_board / "contracts/pinmap.json"
    path.write_text('{"pins": []}', encoding="utf8")
    inspect = backend.inspect_project

    def update_pinmap(root: Path, name: str, *, include_fills: bool) -> tuple:
        """原生回读后修改引脚声明。

        Args:
            root: 工程根目录。
            name: 产品名称。
            include_fills: 是否展开实填铜。

        Returns:
            修改前的设计数据。
        """
        result = inspect(root, name, include_fills=include_fills)
        path.write_text('{"pins":[{"pin":"U1.1","net":"DATA","voltage_v":3.3}]}', encoding="utf8")
        return result

    with monkeypatch.context() as changes:
        changes.setattr(backend, "inspect_project", update_pinmap)
        changed = _run(command, easy_board, code=2)
        assert changed["status"] == "error" and "复核期间" in changed["message"]
    assert _run(command, easy_board)["status"] in ("pass", "manual_review")


def test_crystal_layout(easy_board: Path) -> None:
    """用专业版原生过孔记录验证晶振网络禁过孔约束。

    Args:
        easy_board: 已登记实际连接和原生证据的测试工程。
    """
    path = easy_board / "contracts/pinmap.json"
    pin = {"pin": "U1.1", "net": "DATA", "voltage_v": 3.3, "role": "crystal_clock"}
    path.write_text(json.dumps({"pins": [pin]}), encoding="utf8")
    pcb = easy_board / "hardware/PCB1.epcb2"
    lines = pcb.read_text(encoding="utf8").splitlines()
    lines.insert(1, '{"type":"VIA","id":"via"}||{"netName":"DATA","centerX":200,"centerY":100}|')
    pcb.write_text("\n".join(lines), encoding="utf8")
    report = easy_board / "audit/easyeda.json"
    evidence = json.loads(report.read_bytes())
    evidence["files"] = fingerprints(easy_board)
    report.write_text(json.dumps(evidence), encoding="utf8")
    layout = _run("layout", easy_board, code=1)
    assert layout["drc"]["status"] == "pass"
    assert layout["crystal"] == [{"net": "DATA", "via_count": 1, "status": "fail"}]
    _update_board(easy_board, ("VIA", "via", {"netName": None, "centerX": 200, "centerY": 100}))
    layout = _run("layout", easy_board, code=2)
    assert layout["crystal"][0]["status"] == "missing"


def _update_board(root: Path, *updates: tuple[str, str, dict | None]) -> None:
    """在当前 PCB 内追加更新，再登记本版原生检查。

    Args:
        root: 专业版测试产品。
        *updates: 类型、编号和载荷，空载荷表示删除。
    """
    pcb = root / "hardware/PCB1.epcb2"
    lines = pcb.read_text(encoding="utf8").splitlines()
    end = next(i for i, line in enumerate(lines) if "FOOTPRINT" in line)
    lines[end:end] = [
        json.dumps({"type": tag, "id": key})
        + "||"
        + (json.dumps(row) if row is not None else "")
        + "|"
        for tag, key, row in updates
    ]
    pcb.write_text("\n".join(lines), encoding="utf8")
    report = root / "audit/easyeda.json"
    evidence = json.loads(report.read_bytes())
    evidence["files"] = fingerprints(root)
    report.write_text(json.dumps(evidence), encoding="utf8")


def test_editor_result(easy_board: Path, tmp_path: Path) -> None:
    """官方宿主执行成功时，仍须传回脚本的失败状态并拒绝缺失的结论。

    Args:
        easy_board: 专业版测试产品。
        tmp_path: 存放带 UTF-8 签名的脚本。
    """
    script = tmp_path / "复核.js"
    code = "return {status: 'fail', reason: '网络不一致'}"
    script.write_text(code, encoding="utf-8-sig")
    args = ("easyeda-run", easy_board, "session-id", script, "--timeout", "22")
    with (
        patch("fabloom.adapters.easyeda.cli.shutil.which", return_value="lceda-pro"),
        patch("fabloom.adapters.easyeda.cli.subprocess.run") as run,
    ):
        value = {"status": "fail", "reason": "网络不一致"}
        response = json.dumps({"ok": True, "value": value}).encode()
        run.return_value = subprocess.CompletedProcess([], 0, response)
        assert _run(*args, code=1) == value
        assert run.call_args.kwargs["input"] == code.encode()
        assert run.call_args.args[0][2:] == [
            "--session",
            "session-id",
            "--timeout",
            "22000",
            "--code-file",
            "-",
        ]
        run.return_value = subprocess.CompletedProcess([], 0, b'{"ok":true,"value":{}}')
        assert "status" in _run(*args, code=2)["message"]


def test_mounting_holes(easy_board: Path) -> None:
    """板级圆形非金属孔按板框左上角定位，排除插装孔、槽孔和已删除记录。

    Args:
        easy_board: 带封装焊盘和矩形板框的专业版工程。
    """
    hole = dict(holeType="ROUND", width=100, height=100)
    pad = dict(centerX=125, centerY=300, plated=False, hole=hole)
    _update_board(
        easy_board,
        ("PAD", "mount", pad),
        ("PAD", "pin", dict(pad, plated=True)),
        ("PAD", "slot", dict(pad, hole=dict(hole, holeType="SLOT"))),
        ("PAD", "old", pad),
        ("PAD", "old", None),
    )
    actual = _run("inspect", easy_board)["board"]["mechanical"]
    assert actual["round_drills"] == [{"x_mm": 3.175, "y_mm": 2.54, "diameter_mm": 2.54}]


def test_copper_measurements(easy_board: Path) -> None:
    """从原生图元验证线宽、转角、间距和实填参考面的孔洞。

    Args:
        easy_board: 直线长 400 mil 的双层板。
    """
    line = dict(netName="DATA", layerId=1, startX=100, startY=100, endX=450, endY=100, width=5)
    outer = [0, 0, "L", 800, 0, 800, 400, 0, 400, 0, 0]
    hole = [250, 80, "L", 250, 120, 300, 120, 300, 80, 250, 80]
    fill = {"strokeWidth": 0, "fill": True, "path": [outer, hole]}
    key = json.dumps(["POURED", "ground"])
    _update_board(
        easy_board,
        ("LINE", "signal", line),
        ("LINE", "other", dict(line, netName="CLK", startY=110, endY=110)),
        ("LINE", "silk", dict(line, layerId=3)),
        ("LINE", "bend", dict(line, startX=450, endY=20)),
        ("VIA", "v", {"netName": "CLK", "centerX": 200, "centerY": 110}),
        ("POUR", "ground", {"layerId": 2, "netName": "GND", "path": [outer]}),
        ("POURED", key, {"pourFill": [fill]}),
    )
    (easy_board / "contracts/pinmap.json").write_text(
        json.dumps({"pins": [{"pin": "U1.1", "net": "DATA", "role": "signal", "voltage_v": 3.3}]})
    )
    route = {
        "signals": [
            dict(
                net="DATA",
                height_mm=0.2,
                er=4,
                impedance_ohm=[10, 200],
                delay_ps=1000,
                evidence="speed",
            )
        ],
        "returns": [dict(net="DATA", layer="F.Cu", plane="B.Cu", evidence="plane")],
        "separation": [dict(victim="DATA", aggressor="CLK", clearance_mm=0.15, evidence="gap")],
    }
    (easy_board / "contracts/constraints.json").write_text(json.dumps({"routing": route}))
    board = _run("inspect", easy_board)["board"]
    assert board["tracks"][0]["start"] == board["pad_centers_mm"]["U1.1"][0]
    assert board["vias"][0]["at"] == pytest.approx([5.08, 2.794])
    assert "filled_copper" not in board
    layout = _run("layout", easy_board, code=1)
    assert layout["tracks"]["count"] == 3
    assert {i["rule_id"] for i in layout["tracks"]["issues"]} == {
        "PCB_TRACK_WIDTH",
        "PCB_TRACK_ANGLE",
    }
    detail = _run("constraints", easy_board, "--scope", "routing", code=1)
    assert detail == layout["constraints"]
    results = {r["kind"]: r for r in detail["results"]}
    assert results["signal"]["length_mm"] == pytest.approx(430 * 0.0254)
    assert results["separation"]["gap_mm"] == pytest.approx(0.127)
    assert results["return"]["gaps"][0]["length_mm"] == pytest.approx(1.27)
    for invalid in (None, {"pourFill": [dict(fill, path=[outer, [250, 80, "ARC", 180, 300, 80]])]}):
        _update_board(easy_board, ("POURED", key, invalid))
        report = _run("constraints", easy_board, "--scope", "routing", code=1)
        assert any("实填铜几何" in msg for msg in report["missing"])
        assert all(r["kind"] != "return" for r in report["results"])


def test_native_pour_units_and_arcs(easy_board: Path) -> None:
    """在实际原生坐标系中量测圆形避空和一条跨孔热焊盘连线。

    Args:
        easy_board: 带 400 mil 测试线的双层板。
    """
    board = easy_board / "hardware/PCB1.epcb2"
    board.write_text(
        board.read_text(encoding="utf8").replace(
            '"docType": "PCB"', '"docType": "PCB", "editVersion": "4.1.128"'
        ),
        encoding="utf8",
    )
    outer = [0, 0, "L", 80, 0, 80, 40, 0, 40, 0, 0]
    hole = [25, 10, "ARC", 180, 35, 10, "ARC", 180, 25, 10]
    copper = dict(id="plane", fill=True, strokeWidth=0, path=[outer, hole])
    bridge = dict(id="thermal", fill=False, strokeWidth=1, path=[[30, 4, "L", 30, 16]])
    _update_board(
        easy_board,
        (
            "LINE",
            "signal",
            dict(netName="DATA", layerId=1, startX=100, startY=100, endX=500, endY=100, width=6),
        ),
        (
            "POUR",
            "g",
            dict(
                netName="GND",
                layerId=2,
                path=[["R", 0, 400, 800, 400, 0, 0]],
                pourType={"pourType": "SOLID", "fineness": 8},
            ),
        ),
        ("POURED", json.dumps(["POURED", "g"]), {"pourFill": [copper, bridge]}),
    )
    rule = dict(net="DATA", layer="F.Cu", plane="B.Cu", evidence="plane")
    (easy_board / "contracts/constraints.json").write_text(
        json.dumps({"routing": {"returns": [rule]}})
    )
    result = _run("constraints", easy_board, "--scope", "routing", code=1)
    gaps = next(item["gaps"] for item in result["results"] if item["kind"] == "return")
    # 每条线累计一项缺口，直径 100 mil 减去两侧各 4 mil 描边及中间 10 mil 铜桥。
    assert [gap["length_mm"] for gap in gaps] == pytest.approx([82 * 0.0254], abs=0.002)


def test_physical_layers_and_curves(easy_board: Path) -> None:
    """核对多层叠层顺序、圆弧和未识别有网图元的保守处理。

    Args:
        easy_board: 用作层叠和弧线回读的工程。
    """
    line = dict(netName="DATA", layerId=16, startX=100, startY=100, endX=500, endY=100, width=6)
    _update_board(
        easy_board,
        ("LINE", "signal", line),
        *(("LAYER", str(n), dict(layerId=n, layerType="SIGNAL", use=True)) for n in (15, 16)),
    )
    assert not _run("inspect", easy_board)["board"]["capabilities"]["tracks_mm"]
    _update_board(
        easy_board,
        *(
            ("LAYER_PHYS", json.dumps(["LAYER_PHYS", n]), {"zIndex": i})
            for i, n in enumerate([1, 16, 15, 2])
        ),
    )
    board = _run("inspect", easy_board)["board"]
    assert board["copper_layers"] == ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    assert board["tracks"][0]["layer"] == ["In1.Cu"]
    arc = dict(line, layerId=1, angle=180, arcType="DOT")
    _update_board(easy_board, ("ARC", "a", arc))
    board = _run("inspect", easy_board)["board"]
    assert board["tracks"][1]["mid"] == pytest.approx([7.62, -2.54])
    route = {
        "power": [
            dict(
                net="DATA",
                current_a=0.1,
                copper_um=35,
                rise_c=10,
                ambient_c=25,
                drop_mv=20,
                evidence="load",
            )
        ]
    }
    (easy_board / "contracts/constraints.json").write_text(json.dumps({"routing": route}))
    result = _run("constraints", easy_board, "--scope", "routing", code=2)
    assert not result["results"] and any("圆弧" in msg for msg in result["manual_review"])
    _update_board(easy_board, ("OTHER_TRACE", "unknown", line))
    assert not _run("inspect", easy_board)["board"]["capabilities"]["tracks_mm"]
    _update_board(easy_board, ("OTHER_TRACE", "unknown", None))
    assert _run("inspect", easy_board)["board"]["capabilities"]["tracks_mm"]


def test_invalid_copper(easy_board: Path) -> None:
    """拒绝布尔层号、残缺网络和非法尺寸，按复合键还原有效铜层。

    Args:
        easy_board: 含有效板框、网络与原生检查的测试工程。
    """
    line = dict(netName="DATA", layerId=1, startX=100, startY=100, endX=500, endY=100, width=6)
    _update_board(
        easy_board,
        ("LAYER", "top", None),
        ("LAYER", json.dumps(["LAYER", 1]), {"layerType": "TOP", "use": True}),
        ("LINE", "signal", line),
    )
    assert _run("inspect", easy_board)["board"]["capabilities"]["tracks_mm"]
    for change in ({"layerId": True}, {"width": False}, {"netName": " "}, {"layerId": 16}):
        _update_board(easy_board, ("LINE", "signal", line | change))
        board = _run("inspect", easy_board)["board"]
        assert not board["capabilities"]["tracks_mm"] and board["geometry_issues"]["tracks_mm"]
    _update_board(
        easy_board,
        ("LAYER", json.dumps(["LAYER", 1]), {"layerId": 2, "layerType": "TOP", "use": True}),
    )
    assert "layers" in _run("inspect", easy_board)["board"]["geometry_issues"]


@pytest.mark.parametrize("with_netlist", [True, False])
def test_old_geometry_snapshot(easy_board: Path, with_netlist: bool) -> None:
    """同版毫英寸快照和本轮毫米回读应相等，换线宽后需给出同单位差值。

    Args:
        easy_board: 含旧版原生图元的工程。
        with_netlist: 保存快照时是否已导出制造网表。
    """
    if not with_netlist:
        (easy_board / "hardware/demo.enet").unlink()
    line = dict(netName="DATA", layerId=1, startX=100, startY=100, endX=500, endY=100, width=6)
    _update_board(easy_board, ("LINE", "signal", line))
    result = _run("snapshot", easy_board)
    path = Path(result["path"])
    old = json.loads(path.read_bytes())
    old["board"].update(
        copper_layers=[1, 2],
        tracks=[line],
        capabilities={"tracks_mm": False, "filled_copper": False},
    )
    old["board"].pop("geometry_issues")
    if with_netlist:
        old["schematic"].pop("sha256")
    path.write_text(json.dumps(old), encoding="utf8")
    assert not _run("compare", easy_board, result["snapshot"])["changes"]
    _update_board(easy_board, ("LINE", "signal", dict(line, width=8)))
    diff = _run("compare", easy_board, result["snapshot"])["changes"]
    assert diff["board.tracks"]["before"][0]["width"] == pytest.approx([0.1524])
    assert diff["board.tracks"]["after"][0]["width"] == pytest.approx([0.2032])
    assert "board.copper_layers" not in diff


def test_mixed_native_sources(easy_board: Path) -> None:
    """核对各入口优先使用原生图页，缺页时只读取产品同名归档。

    Args:
        easy_board: 可导出完整归档的专业版工程。
    """
    hardware = easy_board / "hardware"
    manifest = easy_board / "contracts/easyeda.json"
    sheet = hardware / "P1.esch2"
    board = hardware / "PCB1.epcb2"
    netlist = hardware / "demo.enet"
    archive = hardware / "demo.epro2"
    with ZipFile(archive, "x") as bundle:
        bundle.writestr("project2.json", '{"title":"demo"}')
        bundle.writestr("data.epru", sheet.read_bytes() + b"\n" + board.read_bytes())

    # 单独保存的板文件属于另一次修改，通过焊盘网络判断各入口选择了哪个版本。
    board.write_bytes(board.read_bytes().replace(b'"padNet": "DATA"', b'"padNet": "OTHER"'))
    assert _run("draw", easy_board, manifest, code=1)["board"]["status"] == "fail"
    assert _run("inspect", easy_board)["board"]["pads"]["U1.1"] == "OTHER"
    explicit = _run("easyeda-check", manifest, "--netlist", netlist, "--archive", archive)
    assert explicit["board"]["status"] == "pass"

    # 已选择的原生图页有误时，旧归档不能掩盖文档编号冲突。
    sheet.write_bytes(sheet.read_bytes().replace(b'"uuid": "sheet"', b'"uuid": "different"'))
    for args in (("draw", easy_board, manifest), ("inspect", easy_board)):
        assert "编号不符" in _run(*args, code=2)["message"]

    sheet.unlink()
    assert _run("draw", easy_board, manifest)["board"]["status"] == "pass"
    assert _run("inspect", easy_board)["board"]["pads"]["U1.1"] == "DATA"
    checked = _run("easyeda-check", manifest, "--netlist", netlist, "--archive", hardware)
    assert checked["board"]["status"] == "pass"
    snapshot = _run("snapshot", easy_board)
    assert not _run("compare", easy_board, snapshot["snapshot"])["changes"]

    archive.rename(hardware / "other.epro2")
    assert _run("draw", easy_board, manifest, code=2)["status"] == "missing"
    assert _run("inspect", easy_board)["board"] is None


def test_verified_import(easy_board: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """使用真实命令检查只读导入、子目录和核验期间修改输入的处理。

    Args:
        easy_board: 专业版原生工程。
        monkeypatch: 在原生核验完成后模拟用户保存。
    """
    from fabloom.adapters.easyeda import read as module

    manifest = easy_board / "contracts/easyeda.json"
    path = easy_board / "hardware/P1.esch2"
    nested = path.parent / "sheets/P1.esch2"
    nested.parent.mkdir()
    path.rename(nested)
    files = fingerprints(easy_board)
    result = _run("draw", easy_board, manifest)
    assert result["operation"] == "verify_only" and result["board"]["status"] == "pass"
    assert fingerprints(easy_board) == files
    check = module.easyeda_check

    def changed(*args: Path) -> dict:
        """在核验返回前修改原文件。

        Args:
            *args: 暂存的工程与清单。

        Returns:
            修改前的核验结果。
        """
        report = check(*args)
        nested.write_bytes(nested.read_bytes() + b"\n")
        return report

    monkeypatch.setattr(module, "easyeda_check", changed)
    result = _run("draw", easy_board, manifest, code=2)
    assert result["status"] == "error" and "输入发生变化" in result["message"]


def test_impact_and_cost_gate(easy_board: Path) -> None:
    """独立报价变化只复查采购，按指定批量保留实际超支判定。

    Args:
        easy_board: 双器件专业版工程。
    """
    root = easy_board
    _run("task", "create", root, "price", "核对费用", "--stage", "sourcing")
    path = root / "sourcing.json"
    catalog = json.loads(path.read_bytes())
    catalog["offers"]["C1"]["tiers"]["1"] = "2.50"
    path.write_text(json.dumps(catalog))
    impact = _run("impact", root, "--task", "price")
    assert list(impact["reviews"]) == ["sourcing"]
    assert _run("continue", root)["impact"]["reviews"] == impact["reviews"]
    (root / "contracts/cost.json").write_text(
        json.dumps({"currency": "CNY", "bom_per_board": "3.00"})
    )
    check = _run("stage-check", root, "--task", "price", "--quantity", "10", code=1)
    assert check["checks"]["cost"] == _run("cost", root, "--quantity", "10", code=1)
    assert check["checks"]["cost"]["budget"]["bom_per_board"]["remaining"] == "-0.50"


def test_impact_native_links(easy_board: Path) -> None:
    """区分控制器换型和机械锚点移动，追踪双版本端点与采购料号。

    Args:
        easy_board: 含现成 ENET、报价和 PCB 的临时工程。
    """
    root = easy_board
    product = json.loads((root / "product.json").read_bytes())
    product["modules"].extend(["firmware", "enclosure"])
    (root / "product.json").write_text(json.dumps(product))
    pin = dict(pin="U1.1", net="DATA", voltage_v=3.3, gpio=4)
    (root / "contracts/pinmap.json").write_text(json.dumps({"pins": [pin]}))
    size = dict(width_mm=20.32, height_mm=10.16, anchors={"D1": dict(x_mm=12.7, y_mm=7.62)})
    (root / "contracts/mechanical.json").write_text(json.dumps(size))
    _run("task", "create", root, "change", "改版", "--stage", "pcb")
    key = _run("snapshot", root)["snapshot"]
    assert _run("impact", root, "--snapshot", key)["reviews"] == {}
    path = root / "hardware/PCB1.epcb2"
    original = path.read_bytes()
    path.write_bytes(original.replace(b'"x": 500', b'"x": 480'))
    moved = _run("continue", root, "--snapshot", key)["impact"]
    assert {"enclosure", "contracts", "pcb", "manufacturing"} <= moved["reviews"].keys()
    assert "firmware" not in moved["reviews"] and "sourcing" not in moved["reviews"]
    assert moved["links"]["anchors"] == ["D1"]
    board_check = _run("stage-check", root, "--stage", "pcb", code=1)
    assert "D1" in board_check["checks"]["mechanical"]["issues"][0]
    path.write_bytes(original)
    netlist = root / "hardware/demo.enet"
    netlist.write_bytes(netlist.read_bytes().replace(b"U1-IC", b"U1-NEW"))
    changed = _run("impact", root, "--snapshot", key, "--task", "change")
    assert {"electrical", "pinmux", "firmware", "sourcing", "pcb", "enclosure"} <= changed[
        "reviews"
    ].keys()
    assert changed["links"]["offers"] == {"C1": ["U1"]}
    assert changed["links"]["nets"] == ["DATA"] and changed["links"]["pins"] == ["U1.1"]
    assert changed["links"]["pinmap"][0]["gpio"] == 4
    assert "schematic.components.U1" in changed["native_changes"]
    _run("impact", root, "--snapshot", "../bad", code=2)


def test_stage_visual_and_native_reports(easy_board: Path, tiny_png: bytes) -> None:
    """当前整图仍需人工看图，板图改动使图片与原生报告一起失效。

    Args:
        easy_board: 原生 ERC、DRC 有效的专业版工程。
        tiny_png: 独立测试图片。
    """
    root = easy_board
    start = _run("stage-check", root, "--stage", "pcb", code=2)
    assert start["checks"]["layout"]["drc"]["status"] == "pass"
    assert start["checks"]["visual"]["missing"] == ["front", "back"]
    for side in ("front", "back"):
        (root / f"audit/{side}.png").write_bytes(tiny_png)
        _run("render", root, "--side", side, "--confirm-export")
    result = _run("stage-check", root, "--stage", "pcb")
    assert result["status"] == result["checks"]["visual"]["status"] == "manual_review"
    assert "erc" not in result["checks"]
    path = root / "hardware/PCB1.epcb2"
    path.write_bytes(path.read_bytes() + b"\n")
    stale = _run("stage-check", root, "--stage", "pcb", code=2)
    assert stale["checks"]["visual"]["warnings"]
    assert stale["checks"]["layout"]["drc"]["status"] == "missing"


def test_cost_lesson_across_projects(easy_board: Path, tmp_path: Path) -> None:
    """在相同预算、同一批量下复核超支，验证跨产品检索和工作区隔离。

    Args:
        easy_board: 有采购报价的独立双器件工程。
        tmp_path: 包含两个产品和独立子工作区的临时目录。
    """
    from fabloom.project import design_revision

    root = easy_board
    _run("setup", tmp_path, "--agent", "universal")
    target = tmp_path / "other"
    initialize(target)
    _run("task", "create", root, "price", "预算复查", "--stage", "sourcing", "--scope", "power")
    plan = root / "contracts/cost.json"
    plan.write_text(json.dumps({"currency": "CNY", "batches": {"10": {"limit": "18"}}}))
    initial = design_revision(root)
    assert _run("stage-check", root, "--task", "price", "--quantity", "10", code=1)[
        "lesson_candidates"
    ] == ["cost"]
    assert not (root / "audit/lessons").exists()
    _run("lesson", "capture", root, "--task", "price", code=2)
    capture = ("lesson", "capture", root, "--task", "price", "--quantity", "10")
    result = _run(*capture)
    key = result["id"]
    assert result["before"]["result"]["budget"]["batch_total"]["remaining"] == "-2.00"
    assert _run(*capture) == result and design_revision(root) == initial
    assert _run("continue", root)["lessons"][0]["state"] == "open"
    verify = ("lesson", "verify", root, key, "--cause", "小批量单价高", "--fix", "核实小批量新报价")
    promote = ("lesson", "promote", root, key, "--advice", "核对实际购买数量对应的价格档")
    _run(*promote, code=2)
    assert _run(*verify, code=1)["status"] == "fail"
    original = plan.read_bytes()
    plan.write_bytes(original.replace(b'"18"', b'"28"'))
    assert "判据" in _run(*verify, code=2)["message"]
    plan.write_bytes(original)
    catalog = root / "sourcing.json"
    catalog.write_bytes(catalog.read_bytes().replace(b'"1.00"', b'"0.80"'))
    revision = design_revision(root)
    assert _run(*verify)["after"]["result"]["budget"]["batch_total"]["remaining"] == "2.00"
    assert (
        _run("lesson", "list", root, "--details")["lessons"][0]["verification"]["fix"]
        == "核实小批量新报价"
    )
    assert not _run("stage-check", target, "--stage", "sourcing", code=2)["advice"]
    item = _run(*promote)
    assert _run(*promote) == item and design_revision(root) == revision
    _run(*promote[:-1], "冲突建议", code=2)
    rule = item["rule"]
    assert rule["capability"] == "manual_review" and rule["scope"] == "power"
    assert "offers" not in Path(item["path"]).read_text(encoding="utf8")
    _run("task", "create", target, "cost", "复核", "--stage", "sourcing", "--scope", "power")
    _run("task", "create", target, "other", "隔离", "--stage", "sourcing", "--scope", "audio")
    assert rule in _run("context", target, "--task", "cost")["rules"]
    assert rule not in _run("context", target, "--task", "other")["rules"]
    assert rule not in _run("context", target, "--stage", "pcb")["rules"]
    assert rule in _run("rules", "--project", target, "--stage", "sourcing")["rules"]
    assert _run("stage-check", target, "--task", "cost", code=2)["advice"] == [rule]
    assert _run("stage-check", root, "--task", "price", "--quantity", "10")["status"] == "pass"
    _run("setup", target, "--agent", "universal")
    assert rule not in _run("context", target, "--stage", "sourcing")["rules"]
    _run("update", tmp_path)
    _run("uninstall", tmp_path)
    assert rule in _run("rules", "--project", root)["rules"]
    (root / "spec.md").write_text("下一版本", encoding="utf-8")
    assert _run("continue", root)["lessons"][0]["state"] == "stale"
    assert "过期" in _run(*promote, code=2)["message"]
    assert _run("lesson", "retire", tmp_path, key)["changed"]
    assert not _run("lesson", "retire", tmp_path, key)["changed"]
    assert rule not in _run("rules", "--project", root)["rules"]


def test_drc_lesson_integrity(easy_board: Path, tmp_path: Path) -> None:
    """拒绝过期或单独替换的专业版报告，隔离损坏的复盘和建议。

    Args:
        easy_board: 原生文档和完整检查报告。
        tmp_path: 独立工作区。
    """
    root = easy_board
    path = root / "audit/easyeda.json"
    data = json.loads(path.read_bytes())
    data["ratlines"]["items"] = [{"net": "DATA"}]
    path.write_text(json.dumps(data))
    key = _run("lesson", "capture", root, "--stage", "pcb")["id"]
    verify = ("lesson", "verify", root, key, "--cause", "断线", "--fix", "重新接线")
    data["ratlines"]["items"] = []
    path.write_text(json.dumps(data))
    _run(*verify, code=2)
    board = root / "hardware/PCB1.epcb2"
    board.write_bytes(board.read_bytes() + b"\n")
    assert "证据" in _run(*verify, code=2)["message"]
    data["files"] = fingerprints(root)
    path.write_text(json.dumps(data))
    _run(*verify)
    promote = ("lesson", "promote", root, key, "--workspace", tmp_path, "--advice", "复核飞线")
    data["ratlines"]["items"] = [{"net": "DATA"}]
    path.write_text(json.dumps(data))
    assert _run("continue", root)["lessons"][0]["state"] == "stale"
    _run(*promote, code=2)
    data["ratlines"]["items"] = []
    path.write_text(json.dumps(data))
    shared = Path(_run(*promote)["path"])
    shared.write_text("{}")
    check = _run("stage-check", root, "--stage", "pcb", code=2)
    assert check["lesson_warnings"] and not check["advice"] and check["lesson_refs"]
    record = root / f"audit/lessons/{key}.json"
    record.write_bytes(record.read_bytes().replace(b'"ratlines": 1', b'"ratlines": 0'))
    assert "摘要" in _run(*verify, code=2)["message"]
    assert _run("continue", root)["lesson_warnings"]
    _run("lesson", "retire", tmp_path, "../bad", code=2)


def test_replacement_lesson(easy_board: Path) -> None:
    """换料必须源自可复核的原生变化，且确实采购了同一位号的新料。

    Args:
        easy_board: 具备快照和报价能力的专业版工程。
    """
    root = easy_board
    snapshot = _run("snapshot", root)["snapshot"]
    capture = ("lesson", "capture", root, "--snapshot", snapshot, "--ref", "U1")
    _run(*capture, code=2)
    netlist = root / "hardware/demo.enet"
    netlist.write_bytes(netlist.read_bytes().replace(b"U1-IC", b"U1-NEW"))
    change = _run(*capture)
    assert _run("impact", root, "--snapshot", snapshot)["links"]["replacements"] == ["U1"]
    assert change["before"]["criteria"]["change"]["before"]["mpn"] == "U1-IC"
    verify = (
        "lesson",
        "verify",
        root,
        change["id"],
        "--cause",
        "旧料停产",
        "--fix",
        "换为新型号并同步清单",
    )
    _run(*verify, code=1)
    catalog = root / "sourcing.json"
    catalog.write_bytes(catalog.read_bytes().replace(b"U1-IC", b"U1-NEW"))
    assert _run(*verify)["after"]["result"]["offers"][0]["mpn"] == "U1-NEW"
    netlist.write_bytes(netlist.read_bytes().replace(b"U1-NEW", b"U1-OTHER"))
    catalog.write_bytes(catalog.read_bytes().replace(b"U1-NEW", b"U1-OTHER"))
    assert "判据" in _run(*verify, code=2)["message"]


def test_easyeda_module(easy_board: Path, tmp_path: Path) -> None:
    """从专业版原生资料提取模块，核对局部网名转换、逐脚清单和失效报告。

    Args:
        easy_board: 带网表和原生导出报告的独立工程。
        tmp_path: 工作区根目录。
    """
    root = easy_board
    parts = [
        dict(
            reference=ref,
            symbol="Test:Device",
            value=ref + "-IC",
            at=[x, 50],
            properties={"LCSC": code, "MPN": ref + "-IC", "Manufacturer": "Vendor"},
        )
        for ref, code, x in [("U1", "C1", 30), ("D1", "C2", 60)]
    ]
    drawing = dict(
        parts=parts,
        wires=[["U1.1", "D1.1"]],
        labels={"DATA": [30, 50]},
        nets={"/DATA": ["U1.1", "D1.1"]},
    )
    (root / "plan.json").write_text(json.dumps(drawing))
    spec = dict(
        key="demo@1.0.0",
        title="通信端点",
        drawing="plan.json",
        width_mm=12,
        height_mm=6,
        ports={"/DATA": dict(kind="uart", direction="out", voltage_v=[3, 3.6])},
        layout=["靠近接口"],
    )
    path = root / "module.json"
    path.write_text(json.dumps(spec))
    result = _run("module", "publish", root, path, "--workspace", tmp_path)
    assert result["state"] == "native_checked"
    plan = dict(
        modules={"link": spec["key"]},
        instances=[dict(block="link", refs={"U1": "U1", "D1": "D1"}, nets={"/DATA": "/DATA"})],
        external=["/DATA"],
        easyeda=dict(project="demo", document="sheet", board="board"),
    )
    source = root / "assembly.json"
    source.write_text(json.dumps(plan))
    _run("compose", source, "--output", root / "bundle")
    page = json.loads((root / "bundle/easyeda.json").read_bytes())
    assert page["pins"] == {"D1.1": "DATA", "U1.1": "DATA"}
    assert not _run("draw", root, source)["issues"]
    assert not _run("draw", root, root / "bundle/easyeda.json")["issues"]
    drawing["nets"]["/DATA"][0] = "U1.2"
    drawing["wires"][0][0] = "U1.2"
    (root / "plan.json").write_text(json.dumps(drawing))
    assert "引脚" in _run("module", "publish", root, path, code=2)["message"]
    (root / "audit/easyeda.json").write_text("{}")
    assert _run("module", "list", root)["modules"][0]["state"] == "stale"
    assert "过期" in _run("draw", root, source, code=2)["message"]
