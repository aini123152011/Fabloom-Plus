"""在嘉立创专业版独立副本中改版，保存重载并核查原生图元。"""

import json
import math
import shutil
import time
from pathlib import Path
from typing import Any
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

import resvg_py
from gerbonara import LayerStack
from gerbonara.utils import MM
from pydantic import Field, model_validator

from .adapters.easyeda import Page, easyeda_check, invoke, request, run_agent
from .adapters.kicad.author import Name, StrictModel
from .adapters.kicad.read import digest
from .project import write_json, writer


class Move(StrictModel):
    """移动一处现有图元，要求文字和原位置同时吻合。

    Attributes:
        text: 原文字内容，区分大小写。
        before: 原坐标，原理图使用编辑器坐标，PCB 使用 mil。
        after: 目标坐标，单位同原坐标。
    """

    text: Name
    before: tuple[float, float]
    after: tuple[float, float]


class Via(StrictModel):
    """专业版通孔计划，原点与当前 PCB 文档一致。

    Attributes:
        net: 已通过原生引脚核对的网络名。
        x: 水平坐标，单位 mil，向右为正。
        y: 垂直坐标，单位 mil，向上为正。
        hole_diameter: 钻孔直径，单位 mil。
        diameter: 铜环外径，单位 mil。
    """

    net: Name
    x: float = Field(strict=True)
    y: float = Field(strict=True)
    hole_diameter: float = Field(gt=0, strict=True)
    diameter: float = Field(gt=0, strict=True)

    @model_validator(mode="after")
    def validate_ring(self) -> "Via":
        """检查通孔的有效铜环。

        Returns:
            通过几何检查的过孔。

        Raises:
            ValueError: 钻孔占满或超过焊盘外径。
        """
        if self.hole_diameter >= self.diameter:
            raise ValueError("过孔外径必须大于钻孔直径。")
        return self


class Revision(StrictModel):
    """专业版改版计划，图元按原生编号索引。

    Attributes:
        project: 独立副本的名称前缀。
        schematic: 原理图自由文字位置。
        silk: 板面丝印位置。
        vias: 新增的通孔，按计划顺序逐孔写入。
        expected_sha256: 可选的基线归档指纹。
    """

    project: str = Field(pattern=r"^[\w -]{1,60}$")
    schematic: dict[Name, Move] = {}
    silk: dict[Name, Move] = {}
    vias: list[Via] = []
    expected_sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_moves(self) -> "Revision":
        """排除空计划和原地移动。

        Returns:
            含有效位移的计划。

        Raises:
            ValueError: 缺少有效操作。
        """
        moves = [*self.schematic.values(), *self.silk.values()]
        if not (moves or self.vias) or any(m.before == m.after for m in moves):
            raise ValueError("请指定新增过孔或有实际位移的原理图文字、PCB 丝印。")
        if len({(v.x, v.y) for v in self.vias}) != len(self.vias):
            raise ValueError("计划中的过孔位置重复。")
        return self


def verify_archive(path: Path) -> None:
    """核对原生专业版压缩包的工程清单和数据完整性。

    Args:
        path: 专业版工程归档路径。

    Raises:
        ValueError: 压缩包损坏或缺少工程数据。
    """
    try:
        with ZipFile(path) as files:
            names = files.namelist()
            if (
                files.testzip()
                or "project2.json" not in names
                or not any(n.endswith(".epru") for n in names)
            ):
                raise ValueError("专业版归档缺少完整的工程数据。")
    except BadZipFile as exc:
        raise ValueError("专业版归档损坏。") from exc


def check_document(page: Page) -> None:
    """确认当前页面和父工程同时匹配导入副本。

    Args:
        page: 本次操作使用的工程和文档标识。

    Raises:
        ValueError: 当前文档属于其他工程或页面。
    """
    current = invoke(page, "call", "document.current")
    if (
        current.get("parentProjectUuid") != page.project_uuid
        or current.get("uuid") != page.document
    ):
        raise ValueError("工程或文档绑定不符。")


def bound_texts(page: Page, kind: str) -> dict[str, dict]:
    """定位原生文档并读取全部自由文字或丝印。

    Args:
        page: 绑定到新工程的原生页面。
        kind: schematic 或 pcb。

    Returns:
        图元编号到原始属性的映射。

    Raises:
        ValueError: 工程或文档不符、图元重复或枚举不完整。
    """
    action = "schematic.text.list" if kind == "schematic" else "pcb.silk.list"
    response = invoke(page, "call", action)
    check_document(page)
    texts = {row["primitiveId"]: row for row in response["texts"]}
    if (
        len(texts) != len(response["texts"])
        or len(texts) != response.get("count")
        or response.get("partial")
    ):
        raise ValueError(f"{kind} 文字枚举不完整。")
    return texts


def verify_moves(texts: dict[str, dict], moves: dict[str, Move], saved: bool) -> None:
    """按图元真实编号逐项核对文字和位置。

    Args:
        texts: 实际原生图元属性。
        moves: 本次改版计划。
        saved: 重载后核对目标位置，写入前核对原位置。

    Raises:
        ValueError: 图元缺失、文字变化或位置超出原生舍入误差。
    """
    for key, move in moves.items():
        obj = texts.get(key, {})
        point = move.after if saved else move.before
        if (
            obj.get("content", obj.get("text")) != move.text
            or math.dist((obj["x"], obj["y"]), point) > 0.0002
        ):
            raise ValueError(f"图元 {key} 文字或位置与计划不符，预期 {point}。")


def read_vias(page: Page, path: Path) -> dict[str, dict]:
    """以原生精度枚举过孔，拒绝用显示网格的舍入值复验尺寸。

    Args:
        page: 已定位的 PCB 副本。
        path: 原始清单的证据路径。

    Returns:
        按原生编号索引的完整过孔属性。

    Raises:
        ValueError: 清单不完整、精度降级或图元身份不唯一。
    """
    response = invoke(page, "call", "pcb.via.list", "--payload", '{"precise":true}')
    write_json(path, response)
    check_document(page)
    rows = response["vias"]
    vias = {row["primitiveId"]: row for row in rows}
    if (
        len(vias) != len(rows)
        or len(rows) != response.get("count")
        or response.get("partial")
        or response.get("preciseFallbacks")
        or response.get("precision") != "exact"
        or any(not key for key in vias)
    ):
        raise ValueError("无法精确获取完整的 PCB 过孔清单。")
    return vias


def verify_via(actual: dict, expected: dict) -> None:
    """比对网络、坐标、孔径和铜环外径，容差为原生坐标末位的两倍。

    Args:
        actual: 写入回执或重载后的过孔属性。
        expected: 原始清单或新增过孔的写入参数。

    Raises:
        ValueError: 网络、锁定状态或任一几何量超差。
    """
    if (
        actual.get("net") != expected["net"]
        or ("locked" in expected and actual.get("locked") != expected["locked"])
        or any(
            not math.isclose(actual[k], expected[k], rel_tol=0, abs_tol=0.0002)
            for k in ("x", "y", "holeDiameter", "diameter")
        )
    ):
        raise ValueError(f"过孔 {actual.get('primitiveId')} 的网络、位置、孔径或锁定状态发生变化。")


def create_vias(page: Page, vias: list[Via], output: Path) -> dict[str, dict]:
    """检查铜环重叠，逐孔写入并对全板重铺铜。

    Args:
        page: 已校验网表的 PCB 副本。
        vias: 本次新增的过孔计划。
        output: 回执与改版前清单的目录。

    Returns:
        重载后应当存在的原有与新增过孔。

    Raises:
        ValueError: 过孔重叠、创建未确认、编号重复或重铺铜失败。
    """
    expected = read_vias(page, output / "vias-before.json")
    rings = [(row["x"], row["y"], row["diameter"]) for row in expected.values()]
    for via in vias:
        if any(math.hypot(via.x - x, via.y - y) <= (via.diameter + d) / 2 for x, y, d in rings):
            raise ValueError("新增过孔与已有过孔或计划中的铜环相交。")
        rings.append((via.x, via.y, via.diameter))
    for index, via in enumerate(vias, 1):
        payload = via.model_dump(exclude={"hole_diameter"})
        payload["holeDiameter"] = via.hole_diameter
        reply = invoke(page, "call", "pcb.via.create", "--payload", json.dumps(payload))
        write_json(output / f"via-write-{index}.json", reply)
        key = reply.get("primitiveId")
        if not key or key in expected or reply.get("partial"):
            raise ValueError("新增过孔编号未确认，请检查副本。")
        verify_via(reply, payload)
        expected[key] = {**payload, "locked": False}
    rebuilt = invoke(page, "call", "pcb.pour.rebuild")
    write_json(output / "pour-rebuild.json", rebuilt)
    if (
        rebuilt.get("partial")
        or type(rebuilt.get("pours")) is not int
        or type(rebuilt.get("rebuilt")) is not int
        or rebuilt["pours"] < 0
        or rebuilt["rebuilt"] != rebuilt["pours"]
    ):
        raise ValueError("部分铜区未确认重建。")
    return expected


def edit_document(
    page: Page, kind: str, moves: dict[str, Move], output: Path, vias: list[Via] | None = None
) -> None:
    """只对核验过的图元执行单次操作，保存重载后再读完整列表。

    Args:
        page: 副本页面。
        kind: schematic 或 pcb。
        moves: 以原生编号索引的位置变更。
        output: 新建的证据目录。
        vias: 可选的 PCB 过孔变更，与丝印共用一次保存重载。

    Raises:
        ValueError: 写入未确认、部分成功、保存失败或回读发生额外改动。
    """
    before = bound_texts(page, kind)
    write_json(output / f"{kind}-before.json", before)
    verify_moves(before, moves, False)
    for index, (key, move) in enumerate(moves.items(), 1):
        x, y = move.after
        if kind == "schematic":
            command = "schematic.text.move"
            payload: dict[str, Any] = {"moves": [{"primitiveId": key, "x": x, "y": y}]}
        else:
            command = "pcb.silk.set"
            payload = {"primitiveIds": [key], "x": x, "y": y}
        reply = invoke(page, "call", command, "--payload", json.dumps(payload))
        write_json(output / f"{kind}-write-{index}.json", reply)
        if reply.get("verified") is not True or reply.get("partial"):
            raise ValueError(f"图元 {key} 写入未确认，请检查副本。")
    expected = create_vias(page, vias, output) if vias else None
    if invoke(page, "call", kind + ".save").get("saved") is not True:
        raise ValueError(f"{kind} 保存未确认。")
    run_agent("doc", "reload", page.document, "--project", str(page.project_uuid))
    run_agent("doc", "ready", page.document, "--project", str(page.project_uuid))
    after = bound_texts(page, kind)
    write_json(output / f"{kind}-after.json", after)
    if expected is not None:
        actual = read_vias(page, output / "vias-after.json")
        if actual.keys() != expected.keys():
            raise ValueError("重载后的过孔清单存在计划外增删。")
        for key, attributes in expected.items():
            verify_via(actual[key], attributes)
    verify_moves(after, moves, True)
    if before.keys() != after.keys():
        raise ValueError(f"{kind} 出现计划外的图元增删。")
    for key, item in before.items():
        ignored = {"bbox", "x", "y"} if key in moves else {"bbox"}
        if any(
            item.get(k) != after[key].get(k) for k in (item.keys() | after[key].keys()) - ignored
        ):
            raise ValueError(f"{kind} 图元 {key} 发生计划外属性变化。")


def render_layers(output: Path) -> None:
    """按制造板框范围渲染双面铜、阻焊窗、丝印和钻孔。

    Args:
        output: 含专业版 Gerber 压缩包的工程证据目录。

    Raises:
        ValueError: 缺少必要制造层或无有效板框。
    """
    stack = LayerStack.open(output / "layers.zip")
    layers = stack.graphic_layers
    if ("mechanical", "outline") not in layers:
        raise ValueError("制造包缺少板框。")
    outline = layers["mechanical", "outline"]
    (left, bottom), (right, top) = outline.bounding_box(MM)
    width, height = right - left, top - bottom
    if width <= 0 or height <= 0:
        raise ValueError("板框尺寸异常。")
    for side, name in (("top", "front"), ("bottom", "back")):
        shapes: list[str] = []
        for layer, fg, bg in (
            ("copper", "#207767", "#082f35"),
            ("mask", "#f1c96e", "#207767"),
            ("silk", "#ffffff", "#207767"),
        ):
            if (side, layer) not in layers:
                if layer == "silk":
                    continue
                raise ValueError(f"缺少 {side} {layer} 制造层。")
            for obj in layers[side, layer].objects:
                shapes.extend(str(p.to_svg(fg=fg, bg=bg)) for p in obj.to_primitives(unit=MM))
        for source in [outline, *stack.drill_layers]:
            color = "#97adc1" if source is outline else "#03090d"
            for obj in source.objects:
                shapes.extend(
                    str(p.to_svg(fg=color, bg="#082f35")) for p in obj.to_primitives(unit=MM)
                )
        x, direction = (-left, 1) if side == "top" else (right, -1)
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-1 -1 {width + 2} {height + 2}">'
            f'<rect width="{width}" height="{height}" fill="#082f35"/>'
            f'<g transform="translate({x} {top}) scale({direction} -1)">'
            + "".join(shapes)
            + "</g></svg>"
        )
        (output / f"{name}.png").write_bytes(resvg_py.svg_to_bytes(svg_string=svg, width=1800))


def revise_easyeda(
    manifest: Path, archive: Path, plan: Path, output: Path, window: str
) -> dict[str, Any]:
    """将专业版归档导入独立工程，改版、重载、复核并输出可编辑归档与图面。

    Args:
        manifest: 原工程的逐脚预期清单。
        archive: 已保存的专业版 epro2 工程。
        plan: 文字、丝印位置及新增过孔计划。
        output: 独立证据目录，须尚未创建。
        window: easyeda health 报告的本地窗口编号。

    Returns:
        新工程编号、原生检查状态和证据位置，失败时保留现场。

    Raises:
        ValueError: 输入或工程归档无效。
        FileExistsError: 输出目录已存在。
    """
    source = Page.model_validate_json(manifest.read_bytes())
    spec = Revision.model_validate_json(plan.read_bytes())
    if not source.board or not window.strip():
        raise ValueError("需要原理图和 PCB 两个文档标识及目标窗口。")
    if any(via.net not in source.pins.values() for via in spec.vias):
        raise ValueError("新增过孔网络未出现在预期引脚清单中。")
    output = output.resolve()
    verify_archive(archive)
    baseline = digest(archive)
    if spec.expected_sha256 and spec.expected_sha256 != baseline:
        raise ValueError("工程归档与改版基线不一致。")
    output.mkdir(parents=True)
    with writer(manifest.resolve().parent):
        try:
            snapshot = output / "source.epro2"
            shutil.copyfile(archive, snapshot)
            if digest(snapshot) != baseline:
                raise ValueError("快照期间工程发生改变。")
            write_json(output / "plan.json", spec.model_dump(mode="json", exclude_defaults=True))
            name = f"{spec.project} {uuid4().hex[:8]}"
            receipt = request(
                None,
                "project",
                "import",
                "--window",
                window,
                "--file",
                str(snapshot),
                "--name",
                name,
            )
            write_json(output / "import.json", receipt)
            uid = receipt.get("uuid")
            if (
                not uid
                or uid == source.project_uuid
                or receipt.get("created") is not True
                or receipt.get("friendlyName") != name
                or receipt.get("sourceSha256") != baseline
            ):
                raise ValueError("导入回执未确认独立新工程。")
            page = source.model_copy(update={"project": name, "project_uuid": uid})
            locator = output / "page.json"
            write_json(locator, page.model_dump())
            for _ in range(25):
                info = request(None, "project", "info", "--window", window)
                if info.get("uuid") == uid:
                    try:
                        listing = json.loads(run_agent("doc", "ls", "--project", uid, "--json"))
                    except ValueError:
                        listing = {}
                    # 窗口在树加载完成前会返回 documents=null，此时只重读清单。
                    documents = {row["uuid"]: row["type"] for row in listing.get("documents") or []}
                    if (
                        documents.get(page.document) == "schematic"
                        and documents.get(source.board) == "pcb"
                    ):
                        break
                time.sleep(0.5)
            else:
                raise ValueError("新工程及其原理图和 PCB 未同时就绪。")
            run_agent("doc", "open", page.document, "--project", uid)
            run_agent("doc", "ready", page.document, "--project", uid)
            initial = easyeda_check(locator)
            write_json(output / "initial.json", initial)
            if initial["status"] not in ("pass", "manual_review"):
                raise ValueError("导入的原生工程与清单不一致。")
            pcb = page.model_copy(update={"document": source.board})
            if spec.schematic:
                edit_document(page, "schematic", spec.schematic, output)
            bridge = invoke(page, "sch", "bridge-check", "--json")
            write_json(output / "bridge.json", bridge)
            run_agent(
                "sch",
                "export-image",
                "--format",
                "png",
                "--out",
                str(output / "schematic.png"),
                "--project",
                uid,
                "--doc",
                page.document,
            )
            if spec.silk or spec.vias:
                edit_document(pcb, "pcb", spec.silk, output, spec.vias)
            result = easyeda_check(locator)
            write_json(output / "checks.json", result)
            final = output / "candidate.epro2"
            exported = request(
                None,
                "project",
                "export",
                "--window",
                window,
                "--project-uuid",
                uid,
                "--out",
                str(final),
            )
            if exported.get("zipIntegrityVerified") is not True:
                raise ValueError("工程导出未确认。")
            verify_archive(final)
            run_agent(
                "pcb",
                "export-gerber",
                "--window",
                window,
                "--project",
                uid,
                "--doc",
                pcb.document,
                "--out",
                str(output / "layers.zip"),
            )
            render_layers(output)
            if not (output / "schematic.png").read_bytes().startswith(b"\x89PNG"):
                raise ValueError("原理图导图失败。")
            passed = result["status"] in ("pass", "manual_review") and bridge.get("passed") is True
            report = {
                "status": "manual_review" if passed else "fail",
                "project_uuid": uid,
                "checks": result["status"],
                "source_sha256": baseline,
                "archive_sha256": digest(final),
                "evidence": str(output),
            }
        except (OSError, ValueError, KeyError, TypeError, BadZipFile) as exc:
            report = {"status": "fail", "reason": str(exc), "evidence": str(output)}
        write_json(output / "result.json", report)
        return report
