"""将原生检查绑定到产品指定的编辑器和当前硬件版本。"""

from pathlib import Path

from ..adapters import CheckKind
from ..adapters.easyeda.backend import read_report
from ..project import backend_at, fingerprints


def easyeda_report(project: Path, kind: CheckKind) -> dict:
    """独立核对专业版工程的原生检查证据。

    Args:
        project: 工程根目录，可直接核对导出的原生记录。
        kind: 原理图 ERC 或 PCB 详细 DRC。

    Returns:
        绑定当前原生文件摘要的官方检查结果。
    """
    return read_report(project, kind, fingerprints(project))


def erc(project: Path) -> dict:
    """运行原生电气规则检查。

    Args:
        project: 产品根目录。

    Returns:
        ERC 的错误、警告和原生定位信息。
    """
    return backend_at(project).check("erc", fingerprints(project))


def drc(project: Path) -> dict:
    """对当前原生板执行一致性检查或复核已导出的完整证据。

    Args:
        project: 产品工程目录。

    Returns:
        通过版本校验的原生检查结果或缺失原因。
    """
    return backend_at(project).check("drc", fingerprints(project))
