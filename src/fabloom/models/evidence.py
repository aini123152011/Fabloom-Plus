"""约束诊断、计算结果和原厂引文的关联。"""

import re
from typing import Any, Literal

from ..core import StrictModel
from .documents import NUMBER, UNIT, Citation, parameter_row, unit_name


class Report(StrictModel):
    """同一次约束核验的诊断与工程量。

    Attributes:
        citations: 由证据编号索引的原厂参数。
        issues: 确认违反约束的项目。
        missing: 缺少的输入或原生事实。
        manual_review: 需人工确认的模型和证据。
        results: 按规则保存的测量值、裕量和依据。
    """

    citations: dict[str, Citation]
    issues: list[str] = []
    missing: list[str] = []
    manual_review: list[str] = []
    results: list[dict] = []

    @property
    def status(self) -> str:
        """按确认违例、缺少证据、待核工况的优先级汇总结果。

        Returns:
            适用于工程约束和候选选型的共用结论。
        """
        if self.issues:
            return "fail"
        if self.missing:
            return "missing"
        return "manual_review" if self.manual_review else "pass"

    def record(self, kind: str, target: str, evidence: list[str], **values: Any) -> None:
        """登记规则结果，并检查每个引用是否有对应参数。

        Args:
            kind: 规则类别。
            target: 网络、位号或物理引脚。
            evidence: 手册参数编号，允许引用多份手册。
            **values: 该项的工况、判据和实测或计算结果。
        """
        for key in evidence:
            if key not in self.citations:
                self.missing.append(f"{target} 缺少参数证据 {key}")
        self.results.append({"kind": kind, "target": target, "evidence": evidence, **values})

    def require_source(
        self,
        pin: str,
        key: str,
        *limits: float,
        units: tuple[str, ...] = (),
        columns: tuple[Literal["min", "typ", "max", "value"], ...] = (),
    ) -> None:
        """防止跨型号错用参数或把引文中不存在的数值当作手册限值。

        Args:
            pin: 原生物理引脚或位号。
            key: 手册参数编号。
            *limits: 使用原表单位表达的数值，省略时只检查位号。
            units: 各限值的预期单位，按传入顺序逐个比对。
            columns: 对应的限定列，按 min、max、typ 或 value 严格核对。
        """
        item = self.citations.get(key)
        if item is None:
            self.missing.append(f"{pin} 缺少参数证据 {key}")
            return
        if item.ref != pin.partition(".")[0]:
            self.issues.append(f"{pin} 错用了 {item.ref} 的参数 {key}")
        if not limits:
            return
        row = parameter_row(item.header, item.quote) if item.header else None
        if item.header and not row:
            self.issues.append(f"{pin} 的 {key} 缺少可复核的参数列。")
            return
        if not row or not columns:
            self.manual_review.append(f"{pin} 的 {key} 需核对参数列、单位及工况。")
        # 旧引文可能缺少表头。跳过型号、引脚名和封装编号中的数字，保留独立数值。
        tokens: dict[float, set[str]] = {}
        for match in re.finditer(rf"(?<![\w.−+–-])({NUMBER})\s*({UNIT})?(?![\w.])", item.quote):
            value = float(match[1].replace("−", "-").replace("–", "-"))
            tokens.setdefault(value, set()).add(unit_name(match[2] or ""))
        for index, limit in enumerate(limits):
            unit = unit_name(units[index]) if units else ""
            if row and columns:
                if row.unit != unit or row.values.get(columns[index]) != limit:
                    self.issues.append(
                        f"{pin} 的限值 {limit:g} {unit} 未在 {key} 的 {columns[index]} 列找到。"
                    )
            elif limit not in tokens or (unit and not tokens[limit].intersection({"", unit})):
                self.issues.append(
                    f"{pin} 的限值 {limit:g} {unit} 未在 {key} 引文中找到，请核对数值和单位。"
                )
