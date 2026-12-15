# Fabloom-Plus

把 Codex、ZCode、Claude Code、Cursor 等 AI 助手接入本地硬件工程。安装器提供 13 个工程技能和 24 个 MCP 工具，支持 KiCad 10 与嘉立创 EDA 专业版，覆盖原生网表核对、PCB 改版、批量成本比较、仿真和制造资料复验。

1.2.0 增加手册表格与引脚草案提取、候选料工况复算、单页模块组合及备选布局。用 `fabloom report <工程> <新文件.html>` 查看工程检查和实测判据。制造包复验通过后，可在离线报告中按位号或型号定位贴装件。

用 `fabloom datasheet <工程> <关键词>` 搜索本地原厂 PDF。按 `.fabloom/examples/constraints/` 的样例登记手册、引脚与工况后，运行 `fabloom constraints <工程>` 检查 KiCad 原理图和 PCB。`fabloom simulate .fabloom/examples/constraints transient` 可直接复现电源阶跃扫描。[约束配置](https://github.com/aini123152011/Fabloom-Plus/blob/main/docs/guide.md#手册与工程约束)

[项目主页](https://github.com/aini123152011/Fabloom-Plus) · [27 个客户端的配置方式](https://github.com/aini123152011/Fabloom-Plus/blob/main/docs/guide.md#多客户端接入) · [命令与工具](https://github.com/aini123152011/Fabloom-Plus/blob/main/docs/guide.md#命令和工具)

## 在当前工作区安装

准备 Node.js 18.17+ 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)，也可以搭配自带 `venv` 和 `pip` 的 Python 3.12+。首次启动需要联网安装按哈希锁定的依赖。

```sh
npx @zzqbiv05cx/fabloom@latest init
```

安装器会预选检测到的客户端。用方向键移动、空格切换、`a` 全选、`n` 清空、回车确认、`Esc` 取消。根据 `imports` 提示导入 MCP 片段，重新打开工作区，用 `fabloom-design` 开始设计。

## 管理多个工作区

```sh
npm install -g @zzqbiv05cx/fabloom@latest
fabloom doctor --profile core
fabloom setup --codex --zcode --cursor --dry-run
fabloom setup --codex --zcode --cursor
fabloom mcp status
```

| 操作 | 命令 |
| --- | --- |
| 查看客户端和技能 | `fabloom agents`、`fabloom skills list` |
| 追加客户端 | `fabloom setup -a opencode,qwen-code` |
| 创建独立产品目录 | `fabloom init products/sensor --full` |
| 更新工作区 | 更新 npm 包后运行 `fabloom update --dry-run`，确认后执行 `fabloom update` |
| 排查配置 | `fabloom status` 查看 `conflicts`，`fabloom repair` 补齐缺失文件 |
| 移除某个客户端 | `fabloom uninstall -a cursor` |

原生检查需要 KiCad 10，绘图使用 KiCad MCP Server，仿真使用 Ngspice。`fabloom doctor` 可检查 KiCad 接入。完整参考工程随源码提供，Climate C3 样板实测待完成。[使用手册](https://github.com/aini123152011/Fabloom-Plus/blob/main/docs/guide.md) · [参考工程](https://github.com/aini123152011/Fabloom-Plus/tree/main/examples)
