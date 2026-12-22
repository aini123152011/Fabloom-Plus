"""生成验收、实测和报告共同使用的工程版本指纹。"""

import json
from hashlib import sha256
from pathlib import Path

from ..core import digest
from ..core.storage import local_file
from ..models.delivery import MODULES
from ..models.qualification import Qualification
from .context import fingerprints, product_at
from .registry import datasheet_inputs

# 纳入版本指纹和报告防覆盖检查的产品输入子目录。
PRODUCT_INPUT_DIRS: tuple[str, ...] = (
    "contracts",
    "production",
    "firmware",
    "software",
    "enclosure",
    "simulation",
    "easyeda",
)


def design_revision(project: Path) -> str:
    """计算硬件、契约、跨端源码、制造包和验收判据的统一指纹。

    Args:
        project: 产品目录。

    Returns:
        排除审查输出、运行缓存和界面状态的 SHA-256。
    """
    return sha256(json.dumps(revision_inputs(project), sort_keys=True).encode()).hexdigest()


def revision_inputs(project: Path) -> dict[str, str]:
    """列出版本指纹的逐文件依据，供验收和任务恢复共用。

    Args:
        project: 产品根目录。

    Returns:
        产品相对路径及其原始字节摘要。
    """
    inputs = fingerprints(project) | datasheet_inputs(project)
    modules = product_at(project).modules if (project / "product.json").exists() else MODULES
    disabled = set(MODULES).difference(modules)
    paths = [
        project / name
        for name in ("product.json", "spec.md", "sourcing.json", "qualification.json", "build.py")
    ]
    for folder in PRODUCT_INPUT_DIRS:
        if folder in disabled:
            continue
        base = project / folder
        for directory, children, files in base.walk():
            if folder in {"firmware", "software"}:
                # 仅从自动发现中剔除构建产物，验收计划显式列出的镜像仍参与指纹计算。
                children[:] = [
                    d
                    for d in children
                    if d not in {".pio", ".gradle", "build", "managed_components"}
                ]
                files = [
                    f
                    for f in files
                    if f != "local.properties"
                    and f not in {"sdkconfig.watch", "sdkconfig.watch.old"}
                ]
            paths.extend(directory / f for f in files)
    plan = project / "qualification.json"
    if plan.is_file():
        paths.extend(
            local_file(project, name)
            for name in Qualification.model_validate_json(plan.read_bytes())
            .for_modules(modules)
            .artifacts
        )
    for path in paths:
        if (
            path.is_file()
            and "__pycache__" not in path.parts
            and path.name not in (".fabloom.lock", "wifi.json")
        ):
            inputs[path.resolve().relative_to(project.resolve()).as_posix()] = digest(path)
    return inputs
