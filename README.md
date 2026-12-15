<h1 align="center">Fabloom-Plus</h1>

<p align="center"><strong>让 AI 助手读懂原生电路图、修改 PCB，并从保存后的工程核对每个引脚。</strong></p>

<p align="center">
  <a href="https://github.com/aini123152011/Fabloom-Plus/releases"><img alt="GitHub 发行版" src="https://img.shields.io/github/v/release/aini123152011/Fabloom-Plus?label=release&color=087e70"></a>
  <a href="https://www.npmjs.com/package/@zzqbiv05cx/fabloom"><img alt="npm 最新正式版" src="https://img.shields.io/npm/v/%40zzqbiv05cx%2Ffabloom?label=npm&color=cb3837"></a>
  <a href="https://github.com/aini123152011/Fabloom-Plus/actions/workflows/publish.yml"><img alt="构建与安装测试" src="https://github.com/aini123152011/Fabloom-Plus/actions/workflows/publish.yml/badge.svg?branch=main"></a>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> · <a href="#多客户端接入">Agent 接入</a> · <a href="#参考工程">参考工程</a> · <a href="docs/guide.md">使用手册</a> · <a href="docs/guide.md#命令和工具">CLI 与 MCP</a>
</p>

<p align="center">
  <a href="examples/climate/audit/schematic/climate.png"><img width="49%" alt="Climate C3 原理图，包含 USB-C 供电、ESP32-C3 和 SHT40" src="examples/climate/audit/schematic/climate.png"></a>
  <a href="examples/climate/audit/sensor/front/front.png"><img width="46%" alt="Climate C3 双层板正面布线与丝印" src="examples/climate/audit/sensor/front/front.png"></a>
  <br>
  <sub>Climate C3 · 40 × 30 mm · 点击查看原理图与 PCB 正面原图</sub>
</p>

Fabloom-Plus 是一个本地硬件工程工作台。你可以让 Agent 在 **KiCad 10** 或 **嘉立创 EDA 专业版** 中修改设计，再用独立导出的网表、原生 ERC 和 DRC、板面图与改版差异复核结果。选型时可以把库存、包装、阶梯单价和上料费算进整批成本。

## 快速开始

准备 Node.js 18.17+ 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。已有带 `venv` 和 `pip` 的 Python 3.12+ 也可以直接使用。首次启动需要联网安装按哈希锁定的依赖。

在要接入 Agent 的项目目录中运行一次安装器。

```sh
npx @zzqbiv05cx/fabloom@latest init
```

用 <kbd>↑</kbd> <kbd>↓</kbd> 移动，<kbd>空格</kbd> 切换选择，<kbd>Enter</kbd> 确认。安装器会预选已检测到的客户端。重新打开工作区后，可以向助手提出第一个请求。

> 使用 `fabloom-design`，调用 `get_design_rules` 查看 PCB 阶段的规则。列出去耦距离、线宽和需要人工复核的项目，说明每一项需要哪些工程文件。

经常使用 CLI 时，可以全局安装并验证本机的技能与 MCP 服务。

```sh
npm install -g @zzqbiv05cx/fabloom@latest
fabloom doctor --profile core
fabloom mcp status
```

`doctor` 返回 `status: pass` 表示核心环境自检通过。`mcp status` 会建立实际的 stdio 连接，调用一次规则查询并列出各客户端的配置状态。当前源码 1.2.0 提供 **13 个技能、24 个 MCP 工具和 41 个 CLI 命令**。`@latest` 指向 npm 当前正式版。[对照设计方案的功能核查](docs/design-audit.md)

## 从手册到布线

在产品 `datasheets/` 放入原厂 PDF，用 `datasheet` 定位版本、引脚表和电气参数。通过 `contracts/constraints.json` 绑定具体型号、手册摘要、页码和原文。`validate` 对照原生网表检查引脚复用、方向、启动和电气裕量，`layout` 读取实际铜层检查载流、压降与回流。`simulate` 可扫描电源负载和阻容公差。[操作示例与模型范围](docs/guide.md#手册与工程约束)

```powershell
uv run fabloom datasheet examples/climate SDA --filename C2909890.pdf --page 17
uv run fabloom extract-datasheet examples/climate U3 9,17 --filename C2909890.pdf --revision "Version 7.3" --source "Sensirion SHT4x V7.3"
uv run fabloom simulate examples/constraints transient
uv run fabloom report examples/climate dist/climate-review.html
```

`extract-datasheet` 输出带表头、页码、原行和物理脚的待核草案。`compare-parts` 在已声明工况下复算候选供电和额定值，按可行方案的含费整批成本评分。`compose` 预览单页模块实例，`revise-board` 可以从指定位置中筛选较短的连线。离线报告能联动位号、焊盘中心和装配清单，展示九项样板判据。首次导出请选新文件名，Climate 缺实测记录时报告仍会生成，命令退出码为 2。[操作手册](docs/guide.md#新建与改版)

> [!TIP]
> 也可以从 [GitHub Releases](https://github.com/aini123152011/Fabloom-Plus/releases/latest) 下载 `.tgz` 或 Python wheel。使用本地压缩包启动的命令见 [安装手册](docs/guide.md#windows-快速开始)。

## 多客户端接入

支持 27 个具名客户端和一个通用入口。以下命令适用于已全局安装 `fabloom` 的工作区。

| 想做什么 | 命令 |
| --- | --- |
| 查看检测结果与配置路径 | `fabloom agents` |
| 预览 Codex 和 ZCode 的变更 | `fabloom setup --codex --zcode --dry-run` |
| 安装指定客户端 | `fabloom setup -a codex,zcode,claude-code,cursor` |
| 给已有工作区追加客户端 | `fabloom setup` |
| 预览当前版本的升级内容 | `fabloom update --dry-run` |
| 新建含固件、仿真和外壳目录的产品 | `fabloom init products/sensor --full` |

Codex、ZCode、Claude Code、Cursor、Gemini CLI 等 15 个客户端可以直接写入项目配置。其余入口生成 `.fabloom/import/` 下的 MCP 片段，按输出中的 `imports` 在客户端导入。[完整客户端表与升级说明](docs/guide.md#多客户端接入)

## 参考工程

以 Climate C3 为例，USB-C 接口中心从距左边 **14 mm** 移到 **17 mm**。可以对照改版差异查看接口及相连走线，再从同一份机械契约追踪外壳开孔。[改版差异](examples/climate/audit/revision/difference.json) · [机械契约](examples/climate/contracts/mechanical.json) · [外壳模型](examples/climate/enclosure/parts)

| 工程 | 可以复现的任务 | 文件与记录 |
| --- | --- | --- |
| **Climate C3** | ESP32-C3 与 SHT40 温湿度板、双 EDA 检查、报价、固件和上位机 | [KiCad](examples/climate/hardware/climate.kicad_pro) · [嘉立创](examples/climate/easyeda/climate.epro2) · [复核](examples/climate/audit/review.md) |
| **双路指示板** | 从空板放置器件，局部移动两颗电阻并重接走线 | [布局](examples/indicator-board.json) · [改版](examples/indicator/audit/review.md) |
| **四层采样板** | 内层平面、避障布线、从网表提取 RC 低通模型和组合备料 | [板图](examples/sampler-board.json) · [仿真与复核](examples/sampler/audit/review.md) |
| **Serial4** | 单台服务器四路 3.3 V UART 转有线 TCP，支持选装 IP 屏和远端记录 | [接线与固件](examples/serial4/README.md) · [装配复核](examples/serial4/audit/report.html) |
| **VBUS 监测支路** | 读取分压与滤波支路，逐引脚检查连接和封装 | [绘图计划](examples/vbus-monitor.json) · [原生检查](examples/vbus-monitor/audit/review.md) |

> [!NOTE]
> Climate C3 的制板、装配、上电和九项实物验证待完成。嘉立创专业版保留 U3 料号匹配警告。制造文件属于打样候选资料。[实测判据](examples/climate/qualification.json) · [当前验收状态](examples/climate/audit/assessment.json)

## 从源码复现

完整示例随仓库提供。原生网表和 ERC 需要 KiCad 10，电路仿真需要 Ngspice。绘图和嘉立创专业版接入分别需要 KiCad MCP Server 和 `easyeda-agent`。[配置方式](docs/guide.md#python-与源码开发)

```sh
git clone https://github.com/aini123152011/Fabloom-Plus.git
cd Fabloom-Plus
uv sync --locked
uv run fabloom context examples/climate
uv run fabloom connectivity examples/climate
uv run fabloom simulate examples/climate climate
```

[工作台设计方案](Fabloom-Plus-设计方案.md) · [功能与重复项核查](docs/design-audit.md) · [开发与验证](docs/guide.md#开发与验证) · [发布流程](docs/guide.md#软件发布) · [问题反馈](https://github.com/aini123152011/Fabloom-Plus/issues)
