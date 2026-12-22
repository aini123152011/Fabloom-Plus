"""在单次核验中按需读取设计、契约和手册，返回前核对输入版本。"""

from collections.abc import Collection, Iterator
from contextlib import contextmanager
from functools import cached_property
from pathlib import Path

from ..adapters.backend import backend_for
from ..models import Constraints, Pin, PinMap
from ..models.evidence import Report
from ..project.context import CONTRACT_NAMES, get_project_context, read_design
from ..project.registry import datasheet_inputs
from ..rules.constraints import Scope, evaluate_constraints
from ..sourcing.evidence import verify_sources


class ReviewInputs:
    """一次检查专用的工程输入，各项数据首次使用时读取。

    Attributes:
        project: 产品目录。
        context: 本轮开始时的规格、契约和原生文件指纹。
        contracts: 按文件名索引的原始契约。
        modules: 产品启用的模块。
        backend: 绑定本轮产品的原生编辑器。
    """

    def __init__(
        self,
        project: Path,
        *,
        routing: bool,
        contract_names: tuple[str, ...] = CONTRACT_NAMES,
        selected: Collection[str] | None = None,
    ) -> None:
        """记录检查起点。

        Args:
            project: 产品根目录。
            routing: 本轮是否执行板级约束，控制实填铜的读取。
            contract_names: 本轮核验范围，默认覆盖完整工程。
            selected: 临时模块限制，省略时核对全部启用模块。
        """
        self.project = project
        self._routing = routing
        self._contract_names = contract_names
        self._selected = selected
        self.context = get_project_context(
            project, contract_names=contract_names, selected=selected
        )
        self.contracts = self.context["contracts"]
        product = self.context["product"]
        self.modules = product["modules"] if selected is None else selected
        self.backend = backend_for(project, product["name"], product["eda"])
        self._documents: dict[str, str] | None = None

    @cached_property
    def spec(self) -> Constraints:
        """解析工况契约。

        Returns:
            本轮工况，未登记时返回空约束。
        """
        return Constraints.model_validate(self.contracts.get("constraints.json", {}))

    @cached_property
    def pins(self) -> list[Pin]:
        """读取引脚契约。

        Returns:
            按声明顺序排列的引脚，保留重复项供规则诊断。
        """
        return PinMap.model_validate(self.contracts.get("pinmap.json", {"pins": []})).pins

    @cached_property
    def design(self) -> dict:
        """采集本轮原生网表及板图。

        Returns:
            同一版本的设计，仅在声明回流规则时展开实填铜多边形。

        Raises:
            ValueError: 采集与契约读取期间原生设计发生变动。
        """
        routing = self.spec.routing if self._routing else None
        return read_design(self.backend, self.context["files"], bool(routing and routing.returns))

    @cached_property
    def evidence(self) -> Report:
        """记录手册指纹并按型号核对引文。

        Returns:
            可供电气和布线规则分别使用的手册核验结果。
        """
        self._documents = datasheet_inputs(self.project, self.spec.documents)
        return verify_sources(self.project, self.spec, self.design["schematic"])

    def evaluate(self, scope: Scope) -> dict:
        """按指定范围执行已声明的工况约束。

        Args:
            scope: 全部、电气或布线检查范围。

        Returns:
            计算结果和原始证据，尚未登记契约时返回缺失项。
        """
        if "constraints.json" not in self.contracts:
            return {"status": "missing", "missing": ["contracts/constraints.json"]}
        pins = (
            self.pins
            if scope != "routing" and self.spec.electrical and self.design["schematic"]
            else []
        )
        return evaluate_constraints(self.spec, pins, self.design, scope, self.evidence)

    def verify_current(self) -> None:
        """核对检查期间工程与实际使用的手册。

        Raises:
            ValueError: 原生设计、契约、手册或规格已变化。
        """
        if get_project_context(
            self.project, contract_names=self._contract_names, selected=self._selected
        ) != self.context or (
            self._documents is not None
            and datasheet_inputs(self.project, self.spec.documents) != self._documents
        ):
            raise ValueError("复核期间工程、契约或手册已变化，请重新运行。")


@contextmanager
def review_inputs(
    project: Path,
    *,
    routing: bool = True,
    contract_names: tuple[str, ...] = CONTRACT_NAMES,
    selected: Collection[str] | None = None,
) -> Iterator[ReviewInputs]:
    """将回读数据限制在单次命令内，结果交付前再次检查版本。

    Args:
        project: 产品目录。
        routing: 本轮是否包含布线检查，默认按契约读取实填铜。
        contract_names: 按阶段选定的契约，默认核对全部。
        selected: 临时模块限制，省略时核对全部启用模块。

    Yields:
        本次检查共享的输入。

    Raises:
        ValueError: 读取或核验期间输入发生变化。
    """
    inputs = ReviewInputs(
        project, routing=routing, contract_names=contract_names, selected=selected
    )
    yield inputs
    inputs.verify_current()
