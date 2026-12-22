"""检查包目录、依赖方向、编辑器隔离和循环导入。"""

import ast
import json
import subprocess
import sys
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path


def test_package_boundaries() -> None:
    """核对模块和业务包的依赖图，禁止底层反向引用工作流。"""
    src_root = Path(__file__).resolve().parents[1] / "src/fabloom"
    graph: dict[str, set[str]] = {}
    for py in src_root.rglob("*.py"):
        parts = py.relative_to(src_root).with_suffix("").parts
        package = ".".join(("fabloom", *parts[:-1]))
        module = package if py.stem == "__init__" else f"{package}.{py.stem}"
        imports = set()
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                parent = resolve_name("." * node.level + (node.module or ""), package)
                imports.add(parent)
                imports.update(f"{parent}.{alias.name}" for alias in node.names)
            elif isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
        graph[module] = imports
    # 递归核对静态和函数内导入，兼顾 from 包 import 子模块 写法。
    allowed = {
        "core": set(),
        "models": {"core"},
        "adapters": {"core", "models"},
        "project": {"core", "models", "adapters"},
        "engineering": {"core", "models", "project"},
        "rules": {"core", "models", "engineering"},
        "workspace": {"core", "rules", "adapters"},
        "sourcing": {"core", "models", "engineering", "project"},
        "verification": {
            "core",
            "models",
            "project",
            "adapters",
            "engineering",
            "rules",
            "sourcing",
        },
        "manufacturing": {"core", "models", "adapters", "project", "sourcing", "verification"},
        "acceptance": {"core", "models", "project", "engineering", "verification", "manufacturing"},
        "reporting": {"project", "sourcing", "verification", "acceptance"},
    }
    allowed["design"] = set(allowed) - {"reporting"}
    assert {p.name for p in src_root.iterdir() if (p / "__init__.py").is_file()} == set(allowed)
    assert {p.name for p in src_root.glob("*.py")} == {"__init__.py", "cli.py"}
    allowed["cli"] = set(allowed)
    allowed[""] = set()
    dependencies: dict[str, set[str]] = {}
    for module, imports in graph.items():
        deps = (imports & graph.keys()) - {module, "fabloom"}
        graph[module] = deps
        layer = module.split(".")[1] if "." in module else ""
        layers = {dep.split(".")[1] for dep in deps} - {layer}
        dependencies.setdefault(layer, set()).update(layers)
        assert layers <= allowed[layer], (module, layers - allowed[layer])
        if layer == "project":
            assert all(
                dep == "fabloom.adapters.backend" or not dep.startswith("fabloom.adapters.")
                for dep in deps
            ), module
        for backend, other in (("easyeda", "kicad"), ("kicad", "easyeda")):
            if module.startswith(f"fabloom.adapters.{backend}"):
                assert not any(dep.startswith(f"fabloom.adapters.{other}") for dep in deps), module
    tuple(TopologicalSorter(graph).static_order())
    tuple(TopologicalSorter(dependencies).static_order())


def test_workspace_startup() -> None:
    """真实启动工作区命令，防止安装和诊断再次触发所有工程依赖。"""
    script = """
import sys
from fabloom.cli import main
try:
    main()
except SystemExit as exc:
    if exc.code:
        raise
heavy = {"fabloom.design", "fabloom.manufacturing", "pypdf", "gerbonara", "shapely", "resvg_py"}
assert not heavy.intersection(sys.modules), heavy.intersection(sys.modules)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, "doctor"], capture_output=True, encoding="utf-8", check=True
    )
    assert json.loads(result.stdout)["status"] == "pass"
