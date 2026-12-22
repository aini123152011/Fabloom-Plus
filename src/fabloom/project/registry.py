"""读取工程契约和登记手册，计算原始证据的摘要。"""

from pathlib import Path

from ..core import digest
from ..models.contracts import Constraints
from ..models.documents import Document, pdf_path


def registered_constraints(project: Path) -> Constraints:
    """读取手册和工况，供选型、制造和验收使用。

    Args:
        project: 产品根目录。

    Returns:
        已校验的约束，未启用时返回空配置。
    """
    path = project / "contracts/constraints.json"
    if not path.is_file():
        return Constraints()
    return Constraints.model_validate_json(path.read_text(encoding="utf-8-sig"))


def registered_documents(project: Path) -> dict[str, Document]:
    """获取已登记的手册。

    Args:
        project: 产品目录。

    Returns:
        位号到厂商文档的映射。
    """
    return registered_constraints(project).documents


def datasheet_inputs(project: Path, documents: dict[str, Document] | None = None) -> dict[str, str]:
    """计算已登记手册的实际指纹，保留旧工程验收摘要。

    Args:
        project: 产品目录。
        documents: 本次已解析的手册登记，省略时读取工程契约。

    Returns:
        以工程相对路径为键的手册摘要，缺件由约束检查报告。
    """
    inputs = {}
    if documents is None:
        documents = registered_documents(project)
    for document in documents.values():
        file = pdf_path(project, document.file)
        key = f"datasheets/{file.name}"
        if key not in inputs and file.is_file():
            inputs[key] = digest(file)
    return inputs
