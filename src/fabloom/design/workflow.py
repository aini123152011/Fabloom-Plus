"""在设计导入和改版期间冻结输入，并将验收通过的目录一次发布。"""

import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..core import digest
from ..core.storage import publish_directory


class DesignInputs:
    """本次操作使用的原生工程、清单与计划的文件指纹。"""

    def __init__(self, *paths: Path) -> None:
        """在解析输入前记录版本。

        Args:
            *paths: 本次核验所需的文件。

        Raises:
            OSError: 输入文件不存在或不可读。
        """
        self._originals = {path: digest(path) for path in paths}
        self._copies: dict[Path, str] = {}

    def copy(self, source: Path, target: Path) -> str:
        """复制一项输入，供只读核验或归档。

        Args:
            source: 开始时登记的文件。
            target: 暂存目录中的独立路径。

        Returns:
            源文件与副本共享的 SHA-256 摘要。

        Raises:
            ValueError: 副本与开始时登记的输入不一致。
        """
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        expected = self._originals[source]
        if digest(target) != expected:
            raise ValueError(f"复制期间输入发生变化 {source.name}")
        self._copies[target] = expected
        return expected

    def verify(self) -> None:
        """复核源文件和只读副本，防止发布与核验结果不符的内容。

        Raises:
            ValueError: 输入或已核验的副本发生变化。
        """
        for path, expected in (self._originals | self._copies).items():
            if not path.is_file() or digest(path) != expected:
                raise ValueError(f"核验期间输入发生变化 {path.name}，请保存后重试。")


def stage_files(source: Path, paths: list[Path], stage: Path) -> DesignInputs:
    """按原工程的相对路径复制本轮原生文件并核对输入指纹。

    Args:
        source: 原生工程目录。
        paths: 适配器选出的待核验文件。
        stage: 临时核验目录，按需创建子目录。

    Returns:
        用于核验结束时复查源文件与副本的指纹记录。
    """
    native = DesignInputs(*paths)
    for path in paths:
        native.copy(path, stage / path.relative_to(source))
    return native


@contextmanager
def candidate_directory(output: Path) -> Iterator[Path]:
    """为独立候选工程或证据创建与目标同盘的临时目录。

    Args:
        output: 要发布的新目录。

    Yields:
        尚未创建的暂存路径，调用方负责填充和验收。

    Raises:
        FileExistsError: 目标已存在。
    """
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        yield Path(tmp) / "candidate"


def publish_hardware(stage: Path, hardware: Path) -> None:
    """向产品空硬件目录发布已经核验的原生文件。

    Args:
        stage: 只含待发布文件的暂存目录。
        hardware: 目标硬件目录，允许尚未创建。

    Raises:
        OSError: 目标已被占用或目录移动失败。
    """
    # Windows 目录重命名需要空出目标名，rmdir 同时防止覆盖新加入的文件。
    empty = hardware.is_dir()
    if empty:
        hardware.rmdir()
    try:
        publish_directory(stage, hardware)
    except OSError:
        if empty and not hardware.exists():
            hardware.mkdir(exist_ok=True)
        raise
