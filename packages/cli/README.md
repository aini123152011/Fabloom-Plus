# Fabloom-Plus

把 Codex、ZCode、Claude Code、Cursor 等 AI 助手接入本地硬件工程。安装器提供工程技能和 Fabloom CLI，支持 KiCad 10 与嘉立创 EDA 专业版，覆盖方案探索、任务交接、原生网表核对、PCB 改版、批量成本比较、仿真和制造资料复验。

1.2.0 增加手册表格与引脚草案提取、候选料工况复算、单页模块组合及备选布局。用 `fabloom report <工程> <新文件.html>` 查看工程检查和实测判据。制造包复验通过后，可在离线报告中按位号或型号定位贴装件。

用 `fabloom datasheet <工程> <关键词>` 搜索本地原厂 PDF。在产品的 `contracts/constraints.json` 中登记手册、引脚与工况后，运行 `fabloom constraints <工程>` 检查 KiCad 原理图和 PCB。用 `fabloom simulate <工程> <基本名>` 运行产品的仿真模型。[约束配置](https://github.com/aini123152011/Fabloom-Plus/blob/main/docs/guide.md#手册与工程约束)

[项目主页](https://github.com/aini123152011/Fabloom-Plus) · [27 个客户端的配置方式](https://github.com/aini123152011/Fabloom-Plus/blob/main/docs/guide.md#多客户端接入) · [命令与工具](https://github.com/aini123152011/Fabloom-Plus/blob/main/docs/guide.md#命令和工具)

## 在当前工作区安装

准备 Node.js 18.17+ 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)，也可以搭配自带 `venv` 和 `pip` 的 Python 3.12+。首次启动需要联网安装按哈希锁定的依赖。

```sh
npx @zzqbiv05cx/fabloom@latest init
```

安装器会预选检测到的客户端。用方向键移动、空格切换、`a` 全选、`n` 清空、回车确认、`Esc` 取消。重新打开工作区后直接描述目标，例如“用 Fabloom 创建温湿度计，首版只做硬件，先比较两种显示方案”。

## 管理多个工作区

```sh
npm install -g @zzqbiv05cx/fabloom@latest
fabloom doctor
fabloom init --codex --zcode --cursor --dry-run
fabloom init --codex --zcode --cursor
fabloom status
```

| 操作 | 命令 |
| --- | --- |
| 查看客户端和技能 | `fabloom agents`、`fabloom skills list` |
| 追加客户端 | `fabloom setup -a opencode,qwen-code` |
| 创建硬件产品 | `fabloom init products/sensor` |
| 按需启用固件 | `fabloom modules enable products/sensor firmware` |
| 暂停固件交付 | `fabloom modules disable products/sensor firmware` |
| 本轮只继续硬件任务 | `fabloom continue products/sensor --only hardware` |
| 更新工作区 | 更新 npm 包后运行 `fabloom update --dry-run`，确认后执行 `fabloom update` |
| 排查配置 | `fabloom status` 查看 `conflicts`，`fabloom repair` 补齐缺失文件 |
| 移除某个客户端 | `fabloom uninstall -a cursor` |

安装器一次提供 13 个技能。`fabloom modules list <产品目录>` 查询该产品的交付范围。`--only` 仅作用于本次命令，后续按 `continue` 返回的 `context_command` 加载本轮任务资料。停用模块保留原文件和任务，重新启用后可续做。[模块与任务用法](https://github.com/aini123152011/Fabloom-Plus/blob/main/docs/guide.md#产品范围和单次任务)

按工程需要从官网下载相应工具。KiCad 10 用户运行 `fabloom doctor --profile kicad` 检查 `kicad-cli`。嘉立创 EDA 专业版用户可运行 `fabloom doctor --profile easyeda` 检查 `lceda-pro` 和编辑器连接状态。[KiCad 官方下载](https://www.kicad.org/download/) · [嘉立创 EDA 专业版](https://pro.lceda.cn/)

请用官方编辑器保存工程。`draw --source` 导入已保存的 KiCad 单页工程，`easyeda-check` 核对嘉立创导出的网表和工程归档。电路仿真使用 Ngspice。[使用手册](https://github.com/aini123152011/Fabloom-Plus/blob/main/docs/guide.md)
