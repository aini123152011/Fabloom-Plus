"""按原生型号和手册编号核对选型证据。"""

from pathlib import Path

from ..models import Constraints
from ..models.evidence import Report
from .datasheets import verify_document


def verify_sources(project: Path, spec: Constraints, sheet: dict | None) -> Report:
    """对同一份原生网表核对所有手册和引文。

    Args:
        project: 产品根目录。
        spec: 已解析的约束。
        sheet: 原生原理图，缺失时为空。

    Returns:
        仅含手册诊断的报告，供本次检查的各阶段独立复制。
    """
    report = Report(citations=spec.citations)
    if not sheet:
        report.missing.append("手册核对需要原生原理图。")
    if not spec.documents or not spec.citations:
        report.missing.append("缺少手册或参数证据。")
    for key, item in spec.citations.items():
        if item.ref not in spec.documents:
            report.missing.append(f"{key} 缺少 {item.ref} 的手册。")
    for ref, doc in spec.documents.items():
        component = (sheet or {}).get("components", {}).get(ref, {})
        if not component.get("mpn"):
            report.missing.append(f"{ref} 缺少原生型号。")
        elif component["mpn"] != doc.mpn:
            report.issues.append(f"{ref} 原生型号 {component['mpn']} 与手册登记 {doc.mpn} 不符。")
        citations = {k: v for k, v in spec.citations.items() if v.ref == ref}
        result = verify_document(project, doc, citations)
        report.missing.extend(result["missing"])
        report.issues.extend(result["issues"])
        report.manual_review.extend(result["manual_review"])
    return report
