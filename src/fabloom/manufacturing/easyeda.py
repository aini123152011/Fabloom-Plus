"""读取嘉立创专业版原始导出，核对制造层、物料和贴装坐标。"""

import csv
import io
import math
from pathlib import Path
from zipfile import BadZipFile, ZipFile


def _easyeda_table(path: Path) -> list[dict[str, str]]:
    """读取嘉立创专业版的 UTF-16 制表符表格或转存后的 UTF-8 CSV。

    Args:
        path: 官方物料或坐标文件路径。

    Returns:
        以原始英文字段名索引的表格行。
    """
    raw = path.read_bytes()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    text = raw.decode(encoding)
    delimiter = "\t" if "\t" in text.partition("\n")[0] else ","
    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter, strict=True))


def _easyeda_layers(archive: Path, copper_count: int) -> list[str]:
    """按原生铜层数复核嘉立创默认命名的制板层和钻孔文件。

    Args:
        archive: 嘉立创原始 Gerber 压缩包。
        copper_count: 原生工程启用的铜层总数，包含顶层和底层。

    Returns:
        缺失层、重复层或格式异常的说明。
    """
    if copper_count < 2:
        return ["嘉立创原生外层铜信息不完整。"]
    expected = {".GTL", ".GBL", ".GTS", ".GBS", ".GKO"}
    expected.update(f".G{n}" for n in range(1, copper_count - 1))
    issues = []
    try:
        with ZipFile(archive) as files:
            names = files.namelist()
            if len(names) != len(set(names)) or files.testzip() is not None:
                return ["嘉立创制造包重名或校验失败。"]
            extensions = [Path(name).suffix.upper() for name in names]
            if ".DRL" not in extensions:
                issues.append("缺少嘉立创钻孔文件。")
            for ext in sorted(expected):
                if extensions.count(ext) != 1:
                    issues.append(f"嘉立创制板层缺失或重复 {ext}")
            for name, ext in zip(names, extensions, strict=True):
                if ext.startswith(".G") and ext[2:].isdigit() and ext not in expected:
                    issues.append(f"嘉立创存在多余内层 {ext}")
                if ext == ".DRL":
                    data = files.read(name).strip()
                    if b"M48" not in data.splitlines() or not data.endswith(b"M30"):
                        issues.append(f"钻孔文件不完整 {name}")
                elif ext in expected | {".GTO", ".GBO", ".GTP", ".GBP"}:
                    data = files.read(name).strip()
                    if b"%FS" not in data or not data.endswith(b"M02*"):
                        issues.append(f"Gerber 文件不完整 {name}")
    except BadZipFile:
        issues.append("嘉立创制造压缩包损坏。")
    return issues


def check_easyeda_files(
    package: Path, design: dict, excluded: set[str] | None = None
) -> tuple[int, list[str]]:
    """按专业版网表和原生 PCB 逐件核对物料及贴装原点。

    Args:
        package: 含 gerber.zip、bom.csv 与 cpl.csv 的目录。
        design: 同一版本的专业版原理图和 PCB 回读结果。
        excluded: 采购清单明确免采购的位号，默认全部参与核验。

    Returns:
        需要装配的位号数及错误列表。坐标按毫米比较，角度按度比较。
    """
    board = design["board"]
    components = design["schematic"]["components"]
    placements = board["footprints"]
    # 仅双重声明的免采购项可缺席 BOM。原生坐标表仍可能导出这些焊盘。
    omitted = {
        ref for ref in excluded or () if components.get(ref, {}).get("exclude_from_bom") is True
    }
    expected = placements.keys() - omitted
    issues = _easyeda_layers(package / "gerber.zip", len(board["copper_layers"]))
    if design["schematic"].get("instances") or any(
        item["verification"]["status"] != "pass" for item in [design["schematic"], board]
    ):
        issues.append("嘉立创原生文档与独立连接清单不一致。")
    bom: dict[str, str] = {}
    seen: set[str] = set()
    try:
        for row in _easyeda_table(package / "bom.csv"):
            refs = [ref.strip() for ref in row["Designator"].split(",")]
            if int(row["Quantity"]) != len(refs):
                issues.append(f"BOM 数量与位号不符 {refs}")
            for ref in refs:
                part = components.get(ref, {})
                if (
                    ref in bom
                    or ref not in placements
                    or (row["Supplier Part"], row["Manufacturer Part"])
                    != (part.get("lcsc"), part.get("mpn"))
                ):
                    issues.append(f"BOM 位号重复或物料不符 {ref}")
                bom[ref] = row["Footprint"]
        for row in _easyeda_table(package / "cpl.csv"):
            ref = row["Designator"]
            footprint = components[ref].get("footprint_name") if ref in omitted else bom.get(ref)
            if ref in seen or ref not in placements or footprint != row["Footprint"]:
                issues.append(f"CPL 位号重复、未知或封装不符 {ref}")
                continue
            seen.add(ref)
            position = placements[ref]
            # 官方坐标表使用画布坐标原点，板框左上角的相对坐标会翻转 Y 轴。
            point = [float(row[key].removesuffix("mm")) for key in ("Mid X", "Mid Y")]
            angle = math.remainder(float(row["Rotation"]) - position["angle"], 360.0)
            if (
                row["Layer"] != {1: "T", 2: "B"}[position["layer"]]
                or not math.isclose(angle, 0, abs_tol=0.001)
                or not math.dist(point, position["origin_mm"]) <= 0.001
            ):
                issues.append(f"CPL 与原生位置、板面或角度不符 {ref}")
    except (KeyError, TypeError, ValueError, AttributeError, csv.Error) as exc:
        issues.append(f"嘉立创物料表或坐标表格式错误 {exc}")
    if not expected or seen - omitted != expected or set(bom) != expected:
        issues.append("BOM、CPL 与嘉立创 PCB 位号集合不一致。")
    return len(seen - omitted), issues
