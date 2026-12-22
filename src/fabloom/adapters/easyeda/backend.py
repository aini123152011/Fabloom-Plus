"""对接嘉立创 EDA 专业版直接保存的文档和官方导出证据。"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...models import BoardData, SchematicData
from .. import CheckKind, RenderSide
from .archive import native_documents, project_sources
from .read import inspect_project
from .schematic import schematic_layout


def read_report(project: Path, kind: CheckKind, files: dict[str, str]) -> dict:
    """核对专业版检查结果与本次保存的全部原生文件。

    Args:
        project: 产品工程根目录。
        kind: 原理图 ERC 或 PCB 详细 DRC。
        files: 工程当前的原生文件摘要。

    Returns:
        本次原生检查的错误、警告和飞线摘要。过期、截断和未完成的报告均标记为缺失。
    """
    path = project / "audit/easyeda.json"
    if not path.is_file():
        return {"status": "missing", "reason": "请在嘉立创 EDA 中执行检查并保存原生报告。"}
    data = json.loads(path.read_bytes())
    if not files or not isinstance(data, dict) or data.get("files") != files:
        return {"status": "missing", "reason": "工程已变更，请重新导出网表并执行原生检查。"}
    rows = data.get(kind)
    incomplete = {"status": "missing", "reason": "原生检查未完成或明细不完整。"}
    if kind == "erc":
        if not isinstance(rows, list) or any(
            not isinstance(row, dict) or row.get("type") not in {"warn", "error"} for row in rows
        ):
            return incomplete
        errors = [item for item in rows if item["type"] == "error"]
        return {
            "status": "fail" if errors else "pass",
            "errors": errors,
            "warnings": len(rows) - len(errors),
        }
    rats = data.get("ratlines")
    if (
        not isinstance(rows, dict)
        or rows.get("state") not in {"passed", "failed"}
        or rows.get("failedItems") != 0
        or not isinstance(rows.get("violations"), list)
        or rows.get("totalCount") != len(rows["violations"])
        or not isinstance(rats, dict)
        or rats.get("hasMore") is not False
        or not isinstance(rats.get("items"), list)
        or rats.get("total", len(rats["items"])) != len(rats["items"])
    ):
        return incomplete
    passed = rows["state"] == "passed" and not rows["violations"] and not rats["items"]
    return {
        "status": "pass" if passed else "fail",
        "violations": rows["totalCount"],
        "ratlines": len(rats["items"]),
    }


@dataclass(frozen=True)
class EasyEdaBackend:
    """已定位的专业版工程。

    Attributes:
        root: 产品根目录。
        name: 专业版导出文件的共同名称。
    """

    root: Path
    name: str

    def sources(self) -> tuple[Path, Path]:
        """定位专业版导出文件。

        Returns:
            制造网表与归档的约定路径。
        """
        return project_sources(self.root, self.name)

    def has_document(self, schematic: bool) -> bool:
        """核对图面对应的原生清单和文档。

        Args:
            schematic: 为真时核对原理图，否则核对板文件。

        Returns:
            清单及对应原生文档或归档是否存在。
        """
        if not (self.root / "contracts/easyeda.json").is_file():
            return False
        suffix = ".esch2" if schematic else ".epcb2"
        docs = native_documents(self.root / "hardware", self.name)
        return any(path.suffix in {suffix, ".epro2"} for path in docs)

    def inspect(self, include_fills: bool = False) -> tuple[SchematicData | None, BoardData | None]:
        """按清单回读原生文档和制造网表。

        Args:
            include_fills: 展开已保存的实填铜多边形，默认关闭。

        Returns:
            逐脚核验后的原理图与板数据，缺件时对应项为空。
        """
        return inspect_project(self.root, self.name, include_fills=include_fills)

    def upgrade_snapshot(self, folder: Path, design: dict) -> None:
        """从已核对指纹的历史文件补读旧快照，原地更新内存中的证据。

        Args:
            folder: 保存原生文件的快照目录。
            design: 旧版快照的设计数据。
        """
        sheet, board = design["schematic"], design["board"]
        old_sheet = sheet and "sha256" not in sheet
        old_board = board and (
            "capabilities" not in board
            or any(isinstance(layer, int) for layer in board.get("copper_layers", []))
        )
        if not (old_sheet or old_board):
            return
        try:
            previous, pcb = inspect_project(
                folder, self.name, manifest=self.root / "contracts/easyeda.json"
            )
        except ValueError:
            # 当前清单可能已换页，仍可比较原快照中已有的数据。
            return
        if previous and old_sheet:
            sheet["components"] = previous["components"]
        if pcb and old_board:
            for field in ("tracks", "vias", "zones", "copper_layers"):
                board[field] = pcb.get(field)

    def read_rc_sheet(self) -> SchematicData | None:
        """按清单核对实际 ENET 连接及可用的原生实例。

        Returns:
            供自动阻容建模的原理图，缺少网表或清单时留空。
        """
        sheet, _ = self.inspect()
        return sheet

    def layout(self) -> dict[str, Any] | None:
        """按清单提取逐页版面。

        Returns:
            原理图几何，缺少清单或图页时返回空值。
        """
        return schematic_layout(self.root, self.name)

    def check(self, kind: CheckKind, files: dict[str, str]) -> dict:
        """复核官方编辑器保存的原生报告。

        Args:
            kind: 原生检查类型。
            files: 当前工程的原生文件摘要。

        Returns:
            核验结果，报告缺失、截断或过期时返回缺失原因。
        """
        return read_report(self.root, kind, files)

    def render(
        self,
        side: RenderSide,
        region: list[float] | None,
        zones: bool,
        *,
        output: Path | None = None,
    ) -> dict[str, Any]:
        """定位官方编辑器导出的整图和待裁分区。

        Args:
            side: 原理图或目标板面。
            region: 局部裁图需在原生编辑器中导出，单位毫米。
            zones: 是否列出原理图功能分区。
            output: 自动导图的输出目录，专业版使用官方导出路径。

        Returns:
            已保存图片和待人工复核的分区，缺图时给出导出提示。
        """
        image = self.root / "audit" / f"{side}.png"
        if region or not image.is_file():
            return {"status": "missing", "reason": "请使用嘉立创 EDA 导出对应图面或局部截图。"}
        result: dict[str, object] = {
            "status": "manual_review",
            "images": [str(image)],
            "reason": "核对图面与当前文档一致后，用 --confirm-export 登记整图。",
        }
        if zones and side == "schematic":
            geometry = self.layout()
            detected = [
                {"sheet": page["name"], **box}
                for page in (geometry or {}).get("sheets", [])
                for box in page["boxes"]
            ]
            result["zones"] = detected
            if not detected:
                result["hint"] = (
                    "当前原理图尚未检测到分区框，请先按分区规范添加虚线框后在专业版导出高清图。"
                )
        return result
