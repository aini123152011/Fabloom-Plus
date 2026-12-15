<#
.SYNOPSIS
    以当前工作台的锁定版本启动 Codex 和 Fabloom MCP。
.DESCRIPTION
    仅为当前进程提供 MCP 配置，工作目录固定为脚本所属项目根目录。
    其余参数原样传给 Codex，可用 mcp get fabloom 查询解析结果。
#>
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    # Codex 可从其他路径启动服务，明确指定 uv 查找锁文件的目录。
    $projectRoot = (Get-Location).Path
    & codex.cmd -c "mcp_servers.fabloom.command='uv'" -c "mcp_servers.fabloom.args=['run','--locked','fabloom-mcp']" -c "mcp_servers.fabloom.cwd='$projectRoot'" @args
    $result = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $result
