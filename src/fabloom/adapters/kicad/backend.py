"""用 KiCad 官方程序和原生文件提供工程级操作。"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...models import BoardData, SchematicData
from .. import CheckKind, RenderSide
from .read import board_data, native_check, schematic_data
from .render import render, render_zones
from .schematic import schematic_layout


@dataclass(frozen=True)
class KiCadBackend:
    """已定位的 KiCad 工程。

    Attributes:
        root: 产品根目录。
        name: 原生文件的共同名称。
    """

    root: Path
    name: str

    def sources(self) -> tuple[Path, Path]:
        """定位原理图和板文件。

        Returns:
            同名的顶层原理图和 PCB 路径。
        """
        base = self.root / "hardware" / self.name
        return base.with_suffix(".kicad_sch"), base.with_suffix(".kicad_pcb")

    def has_document(self, schematic: bool) -> bool:
        """核对图面对应的原生文件。

        Args:
            schematic: 为真时核对原理图，否则核对板文件。

        Returns:
            原生文件是否存在。
        """
        sheet, board = self.sources()
        return (sheet if schematic else board).is_file()

    def inspect(self, include_fills: bool = False) -> tuple[SchematicData | None, BoardData | None]:
        """回读当前工程的实际连接和几何信息。

        Args:
            include_fills: 是否展开各层实填铜多边形，默认关闭。

        Returns:
            原理图和板数据，缺失的文件对应空值。
        """
        sheet, board = self.sources()
        return (
            schematic_data(sheet) if sheet.is_file() else None,
            board_data(board, include_fills) if board.is_file() else None,
        )

    def upgrade_snapshot(self, folder: Path, design: dict) -> None:
        """从已核对指纹的历史文件补读旧快照，原地更新内存中的证据。

        Args:
            folder: 保存原生文件的快照目录。
            design: 旧版快照的设计数据。
        """
        sheet, board = self.sources()
        schematic = design["schematic"]
        if schematic and "functions" not in schematic:
            design["schematic"] = schematic_data(folder / "hardware" / sheet.name)
        pcb = design["board"]
        if pcb and (
            "copper_layers" not in pcb
            or "pad_centers_mm" not in pcb
            or any("outlines" not in zone for zone in pcb.get("zones", []))
        ):
            design["board"] = board_data(folder / "hardware" / board.name)

    def read_rc_sheet(self) -> SchematicData:
        """读取自动 RC 模型所需的符号和网络。

        Returns:
            含原生库符号标识的网表。
        """
        return schematic_data(self.sources()[0])

    def layout(self) -> dict[str, Any] | None:
        """提取原理图及层次子页的版面。

        Returns:
            毫米制逐页图元，缺少顶层原理图时返回空值。
        """
        sheet, _ = self.sources()
        return schematic_layout(sheet) if sheet.is_file() else None

    def check(self, kind: CheckKind, files: dict[str, str]) -> dict:
        """从本次工程文件中运行 ERC 或带原理图一致性的 DRC。

        Args:
            kind: 原生检查类型。
            files: 本次工程的原生文件摘要，用于核实运行条件。

        Returns:
            官方检查结果或缺失的原生文件名。
        """
        sheet, board = self.sources()
        required = (sheet,) if kind == "erc" else (sheet, board)
        for path in required:
            if path.relative_to(self.root).as_posix() not in files:
                return {"status": "missing", "reason": f"缺少 {path.name}"}
        return native_check(sheet if kind == "erc" else board)

    def render(
        self,
        side: RenderSide,
        region: list[float] | None,
        zones: bool,
        *,
        output: Path | None = None,
    ) -> dict[str, Any]:
        """导出原生图面或逐区裁剪原理图。

        Args:
            side: 原理图或目标板面。
            region: 可选左上角和宽高，单位毫米。
            zones: 是否按原理图功能分区裁图。
            output: 独立输出目录，省略时自动创建。

        Returns:
            图片路径、分区信息和复核状态。

        Raises:
            ValueError: 裁图参数冲突或官方工具导图失败。
        """
        sheet, pcb = self.sources()
        source = sheet if side == "schematic" else pcb
        if not source.is_file():
            return {"status": "missing", "reason": f"缺少 {source.name}"}
        output = output or self.root / "audit/renders" / f"{side}-{uuid4().hex[:10]}"
        if zones and side == "schematic":
            if region is not None:
                raise ValueError("--zones 与 --region 不能同时使用。")
            geometry = schematic_layout(source)
            detected = [
                {"sheet": page["name"], "name": box.get("title") or f"zone-{idx}", **box}
                for page in geometry["sheets"]
                for idx, box in enumerate(page["boxes"], 1)
            ]
            if not detected:
                return {
                    "status": "missing",
                    "reason": "原理图中未检测到分区框，请先绘制虚线矩形分区框或运行 schematic-layout 检查。",
                }
            zone_images = render_zones(source, output, detected)
            return {
                "status": "manual_review",
                "images": [item["image"] for item in zone_images],
                "zones": zone_images,
            }
        return {"status": "manual_review", "images": render(source, output, side, region)}
