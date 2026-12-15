"""通过官方 MCP SDK 暴露与命令行共享的工程操作。"""

from mcp.server.fastmcp import FastMCP

from .acceptance import assess_product, prepare_trial, record_trial
from .adapters.easyeda import easyeda_check
from .board import revise_board
from .checks import (
    check_connectivity,
    check_constraints,
    check_layout,
    get_design_rules,
    render_design,
    validate_contracts,
)
from .datasheets import search_datasheets
from .easyeda_revision import revise_easyeda
from .extraction import extract_datasheet
from .modules import compose_drawing
from .production import verify_release
from .project import compare_design, get_project_context, inspect_design
from .report import review_report
from .simulation import simulate
from .sourcing import compare_parts, estimate_cost
from .stencil import check_stencil

server = FastMCP("fabloom")
for operation in (
    get_project_context,
    get_design_rules,
    validate_contracts,
    search_datasheets,
    extract_datasheet,
    compose_drawing,
    check_constraints,
    inspect_design,
    check_connectivity,
    check_layout,
    revise_board,
    render_design,
    compare_design,
    estimate_cost,
    compare_parts,
    easyeda_check,
    revise_easyeda,
    check_stencil,
    verify_release,
    simulate,
    prepare_trial,
    record_trial,
    assess_product,
    review_report,
):
    server.add_tool(operation, structured_output=True)


def main() -> None:
    """启动标准输入输出服务，将标准输出保留给 MCP 协议。"""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
