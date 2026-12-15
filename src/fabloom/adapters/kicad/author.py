"""通过 KiCad MCP 放置和接线，坐标以原生符号的实际引脚为准。"""

import json
import os
import re
import shutil
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, Self, TextIO, cast

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import executable

Point = tuple[float, float]
Name = Annotated[str, Field(min_length=1)]
TOOLS = {
    "create_project",
    "add_schematic_component",
    "get_schematic_pin_locations",
    "add_schematic_wire",
    "add_schematic_net_label",
    "add_schematic_text",
    "autoplace_schematic_fields",
    "set_schematic_property_position",
}


class StrictModel(BaseModel):
    """统一拒绝未知字段和非有限数值，避免拼写错误静默改变电路。"""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Part(StrictModel):
    """单个原理图符号的放置要求。

    Attributes:
        reference: 唯一位号，电源符号用井号前缀。
        symbol: KiCad 库名和符号名，以冒号分隔。
        value: 显示值，如电阻的阻值。
        footprint: 对应的完整封装库标识。
        at: 图纸上符号原点的横纵坐标，单位为毫米。
        angle: 逆时针旋转的角度，单位为度。
        fields: 位号和数值的绝对位置，单位为毫米，优先于自动排版。
        properties: 隐藏的采购属性，保存后由原生网表回读。
    """

    reference: str = Field(pattern=r"^#?[A-Za-z]+[0-9]+$")
    symbol: str = Field(pattern=r"^[^:]+:[^:]+$")
    value: Name
    footprint: str = ""
    at: Point
    angle: Literal[0, 90, 180, 270] = 0
    fields: dict[Literal["Reference", "Value"], Point] = {}
    properties: dict[Literal["MPN", "LCSC", "Manufacturer"], Name] = {}


class Note(StrictModel):
    """原理图自由文本。

    Attributes:
        text: 工程说明或电气约束。
        at: 起点的横纵坐标，单位为毫米。
        size: 字高，单位为毫米。
        bold: 是否加粗显示。
    """

    text: Name
    at: Point
    size: float = Field(default=1.27, gt=0)
    bold: bool = False


class Drawing(StrictModel):
    """单页绘图计划和独立验收网表。

    Attributes:
        paper: 横向纸张规格。
        parts: 依次放置的符号。
        wires: 导线路径，每个节点使用位号.引脚号或毫米坐标。
        labels: 局部网络标签及一个或多个毫米坐标。
        stacked: 重叠引脚到同一符号上已接线引脚的映射。
        no_connect: 有意悬空的引脚，由 KiCad 写入未连接标记。
        notes: 图纸上的说明文字。
        nets: KiCad 导出网名到实体引脚列表的映射，局部网名保留斜杠。
    """

    paper: Literal["A5", "A4", "A3"] = "A4"
    parts: list[Part] = Field(min_length=1)
    wires: list[Annotated[list[Name | Point], Field(min_length=2)]] = Field(min_length=1)
    labels: dict[Name, Point | Annotated[list[Point], Field(min_length=1)]] = {}
    stacked: dict[Name, Name] = {}
    no_connect: list[Name] = []
    notes: list[Note] = []
    nets: dict[Name, Annotated[list[Name], Field(min_length=2)]] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_pins(self) -> Self:
        """在启动编辑器之前检查位号和引脚归属。

        Returns:
            通过一致性检查的计划。

        Raises:
            ValueError: 存在重复位号、冲突引脚或缺少接线的预期节点。
        """
        refs = {part.reference for part in self.parts}
        if len(refs) != len(self.parts):
            raise ValueError("器件位号重复")
        wired = {p for wire in self.wires for p in wire if isinstance(p, str)}
        if len(set(self.no_connect)) != len(self.no_connect):
            raise ValueError("悬空引脚重复")
        for pin in self.no_connect:
            ref, _, number = pin.partition(".")
            if ref not in refs or not number or pin in wired or pin in self.stacked:
                raise ValueError(f"悬空引脚未知或已有连线 {pin}")
        for pin, target in self.stacked.items():
            if (
                pin in wired
                or target not in wired
                or pin.partition(".")[0] != target.partition(".")[0]
            ):
                raise ValueError(f"重叠引脚应指向同一器件的已接线引脚 {pin}")
        wired.update(self.stacked)
        pins: set[str] = set()
        for endpoints in self.nets.values():
            for pin in endpoints:
                if pin in self.stacked and self.stacked[pin] not in endpoints:
                    raise ValueError(f"重叠引脚的网络不一致 {pin}")
                if pin in pins or pin.startswith("#") or pin not in wired:
                    raise ValueError(f"预期网表中引脚重复、虚拟或缺少接线 {pin}")
                pins.add(pin)
        for pin in wired:
            ref, _, number = pin.partition(".")
            if not number or ref not in refs or (not ref.startswith("#") and pin not in pins):
                raise ValueError(f"未知或未声明网络的引脚 {pin}")
        return self


def server_parameters(server: Path | None = None) -> StdioServerParameters:
    """准备 KiCad MCP 的独立运行环境。

    Args:
        server: Node.js 服务入口，默认查找环境变量和本地安装。

    Returns:
        带 KiCad 专用 Python 环境的标准输入输出客户端参数。

    Raises:
        ValueError: 找不到服务入口或所需运行时。
    """
    entry = str(server) if server else os.getenv("KICAD_MCP_SERVER", "")
    if not entry and Path("D:/Tools/KiCAD-MCP-Server/dist/index.js").is_file():
        entry = "D:/Tools/KiCAD-MCP-Server/dist/index.js"
    if entry:
        if not Path(entry).is_file():
            raise ValueError(f"找不到 KiCad MCP 入口 {entry}")
        command = shutil.which("node")
        args = [str(Path(entry).resolve())]
    else:
        command, args = shutil.which("kicad-mcp"), []
    if not command:
        raise ValueError("请安装 Node.js 和 KiCad MCP，设置 KICAD_MCP_SERVER 指向 dist/index.js。")
    env = {"LOG_LEVEL": "error", "NODE_ENV": "production", "PYTHONUTF8": "1"}
    python = Path(os.environ.get("KICAD_PYTHON", executable().with_name("python.exe")))
    if python.is_file():
        env["KICAD_PYTHON"] = str(python)
        if os.name == "nt":
            env["PYTHONPATH"] = str(python.parent / "Lib/site-packages")
    for key in (
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "TEMP",
        "TMP",
        "KICAD10_SYMBOL_DIR",
        "KICAD10_FOOTPRINT_DIR",
    ):
        if key in os.environ:
            env[key] = os.environ[key]
    return StdioServerParameters(command=command, args=args, env=env)


@asynccontextmanager
async def connection(server: Path | None = None) -> AsyncIterator[tuple[ClientSession, dict]]:
    """连接 KiCad MCP，协商版本并枚举工具。

    Args:
        server: 可选的本地服务入口路径。

    Yields:
        已初始化的会话和实测能力清单。退出上下文时关闭子进程。

    Raises:
        ValueError: 握手或工具调用失败，附带底层诊断。
    """
    params = server_parameters(server)
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as log:
        try:
            async with (
                stdio_client(params, errlog=cast(TextIO, log)) as streams,
                ClientSession(
                    streams[0], streams[1], read_timeout_seconds=timedelta(seconds=150)
                ) as session,
            ):
                info = await session.initialize()
                tools = {tool.name for tool in (await session.list_tools()).tools}
                yield (
                    session,
                    {
                        "server": info.serverInfo.name,
                        "version": info.serverInfo.version,
                        "available": sorted(TOOLS & tools),
                        "missing": sorted(TOOLS - tools),
                    },
                )
        except Exception as exc:
            cause = exc
            while isinstance(cause, ExceptionGroup):
                cause = cause.exceptions[0]
            log.seek(0)
            detail = log.read()[-500:] if not isinstance(cause, ValueError) else ""
            raise ValueError(f"KiCad MCP 调用失败 {cause} {detail}".strip()) from exc


async def call(session: ClientSession, tool: str, **args: Any) -> str:
    """执行一次 KiCad MCP 请求并统一协议错误与业务错误。

    Args:
        session: 已初始化的客户端会话。
        tool: 服务端工具名。
        **args: 符合工具输入模式的参数。

    Returns:
        按原顺序合并的文本响应。

    Raises:
        ValueError: 服务端返回失败标志或格式异常的 JSON。
    """
    result = await session.call_tool(tool, args)
    text = "\n".join(item.text for item in result.content if isinstance(item, TextContent))
    if (
        result.isError
        or text.startswith("Failed")
        or (text.startswith("{") and json.loads(text).get("success") is False)
    ):
        raise ValueError(f"{tool} 失败 {text}")
    return text


async def draw(
    folder: Path, name: str, plan: Drawing, server: Path | None = None, sync_board: bool = False
) -> dict:
    """在空的暂存目录创建 KiCad 工程并保存连线。

    Args:
        folder: 调用方独占的硬件暂存目录。
        name: 不含扩展名的工程标识。
        plan: 已校验的原理图计划。
        server: 可选的 KiCad MCP 入口。
        sync_board: 是否在保存后执行原理图到 PCB 的封装同步。

    Returns:
        服务版本和工具能力清单，电气结果需由独立进程回读。

    Raises:
        ValueError: 目标非空、服务能力不足、引脚解析失败或导线几何无效。
    """
    if not re.fullmatch(r"[\w-]+", name) or (folder.exists() and any(folder.iterdir())):
        raise ValueError("工程名只能包含文字、数字、下划线和短横线，暂存目录必须为空。")
    async with connection(server) as (session, capabilities):
        if capabilities["missing"]:
            raise ValueError(f"缺少绘图工具 {capabilities['missing']}")
        await call(session, "create_project", path=str(folder), name=name, paper=plan.paper)
        schematic = folder / f"{name}.kicad_sch"

        async def edit(tool: str, **args: Any) -> str:
            """把单次编辑限定在本次创建的图纸上。

            Args:
                tool: 原理图操作名称。
                **args: 操作专用参数。

            Returns:
                服务端响应的文本内容。
            """
            return await call(session, tool, schematicPath=str(schematic), **args)

        locations: dict[str, Point] = {}
        for part in plan.parts:
            await edit(
                "add_schematic_component",
                **part.model_dump(exclude={"at", "fields", "properties"}),
                position={"x": part.at[0], "y": part.at[1]},
            )
            # 官方纯机械孔没有引脚，MCP 查询会报错。带焊盘的 MountingHole_Pad 仍需核对。
            if part.symbol != "Mechanical:MountingHole":
                response = await edit("get_schematic_pin_locations", reference=part.reference)
                pins = re.findall(r"Pin (\S+) .*?: x=([-\d.]+), y=([-\d.]+)", response)
                if not pins:
                    raise ValueError(f"无法解析 {part.reference} 引脚 {response}")
                for pin, x, y in pins:
                    locations[f"{part.reference}.{pin}"] = (round(float(x), 5), round(float(y), 5))
            for key, value in part.properties.items():
                await edit(
                    "set_schematic_component_property",
                    reference=part.reference,
                    name=key,
                    value=value,
                    hide=True,
                )

        for pin, target in plan.stacked.items():
            if pin not in locations or locations[pin] != locations.get(target):
                raise ValueError(f"官方符号中引脚未重叠 {pin} 和 {target}")
        for pin in plan.no_connect:
            if pin not in locations:
                raise ValueError(f"官方符号缺少悬空引脚 {pin}")
            await edit("add_no_connect", position=locations[pin])

        for wire in plan.wires:
            try:
                points = [locations[p] if isinstance(p, str) else p for p in wire]
            except KeyError as exc:
                raise ValueError(f"官方符号缺少引脚 {exc}") from exc
            for start, end in zip(points, points[1:], strict=False):
                if start == end or (start[0] != end[0] and start[1] != end[1]):
                    raise ValueError(f"原理图导线需正交且长度大于零 {start} → {end}")
            await edit("add_schematic_wire", waypoints=points, snapToPins=False)
        for label, positions in plan.labels.items():
            for at in positions if isinstance(positions, list) else [positions]:
                await edit("add_schematic_net_label", netName=label, position=at)
        for note in plan.notes:
            await edit(
                "add_schematic_text",
                text=note.text,
                position=note.at,
                fontSize=note.size,
                bold=note.bold,
            )
        await edit("autoplace_schematic_fields")
        for part in plan.parts:
            for field, (x, y) in part.fields.items():
                await edit(
                    "set_schematic_property_position",
                    reference=part.reference,
                    property=field,
                    x=x,
                    y=y,
                    angle=0,
                )
        board = schematic.with_suffix(".kicad_pcb")
        if sync_board:
            await edit("sync_schematic_to_board", boardPath=str(board))
            capabilities["available"].append("sync_schematic_to_board")
        else:
            board.unlink(missing_ok=True)
        return capabilities
