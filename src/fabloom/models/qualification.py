"""实测工况、验收限值与交付件契约。"""

from collections.abc import Collection
from pathlib import PureWindowsPath

from pydantic import Field, field_validator, model_validator

from ..core import Name, StrictModel
from .delivery import MODULES, ModuleName


class Criterion(StrictModel):
    """实测验收项目的闭区间。

    Attributes:
        description: 测试工况与测量方法。
        unit: 物理单位，定性项目使用 bool 并以 0、1 记录。
        minimum: 允许的最小值。
        maximum: 允许的最大值。
        module: 可选的所属模块，省略时适用于整个产品。
    """

    description: Name
    unit: Name
    minimum: float
    maximum: float
    module: ModuleName | None = None

    @model_validator(mode="after")
    def limits(self) -> "Criterion":
        """校验测量边界。

        Returns:
            可用于判断实测结果的区间。

        Raises:
            ValueError: 下限大于上限或定性项目允许失败值。
        """
        if self.minimum > self.maximum or (
            self.unit == "bool" and (self.minimum, self.maximum) != (1, 1)
        ):
            raise ValueError("实测边界无效，定性项目需以 1 为通过值。")
        return self


class Qualification(StrictModel):
    """当前产品的验收范围。

    Attributes:
        circuits: 需逐一运行的仿真电路名。
        artifacts: 必须存在且纳入实测版本的工程相对路径。
        checks: 实测项目名到判据的映射。
    """

    circuits: list[Name] = []
    artifacts: list[Name] = []
    checks: dict[Name, Criterion] = Field(min_length=1)

    @field_validator("artifacts")
    @classmethod
    def artifact_paths(cls, names: list[str]) -> list[str]:
        """统一交付件的相对路径，使不同平台识别同一模块目录。

        Args:
            names: 产品根目录下的文件路径。

        Returns:
            使用正斜杠的工程相对路径。

        Raises:
            ValueError: 绝对路径、上级目录或空路径。
        """
        paths = [PureWindowsPath(name) for name in names]
        if any(path.anchor or ".." in path.parts or not path.parts for path in paths):
            raise ValueError("验收产物须填写产品目录内的相对文件路径。")
        return [path.as_posix() for path in paths]

    def for_modules(self, modules: Collection[str]) -> "Qualification":
        """按产品范围选取交付件、电路和实测判据，保留通用项目。

        Args:
            modules: 产品正式启用的模块。

        Returns:
            本版适用的验收项目，源计划保留所有历史声明。
        """
        disabled = set(MODULES).difference(modules)
        return self.model_copy(
            update={
                "artifacts": [
                    name
                    for name in self.artifacts
                    if name.partition("/")[0].lower() not in disabled
                ],
                "circuits": [] if "simulation" in disabled else self.circuits,
                "checks": {
                    name: rule for name, rule in self.checks.items() if rule.module not in disabled
                },
            }
        )
