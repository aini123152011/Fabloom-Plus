"""产品工程管理与原生设计的公共入口。"""

from ..core.storage import publish_directory, write_json, writer
from .context import (
    Product,
    backend_at,
    fingerprints,
    get_project_context,
    initialize,
    inspect_design,
    product_at,
    sources,
)
from .history import compare_design, snapshot
from .revision import design_revision

__all__ = [
    "Product",
    "backend_at",
    "compare_design",
    "fingerprints",
    "design_revision",
    "get_project_context",
    "initialize",
    "inspect_design",
    "product_at",
    "publish_directory",
    "snapshot",
    "sources",
    "write_json",
    "writer",
]
