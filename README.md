<h1 align="center">Fabloom-Plus</h1>

<p align="center"><strong>让 AI 助手读懂原生电路图、修改 PCB，并从保存后的工程核对每个引脚。</strong></p>

<p align="center">
  <a href="https://github.com/aini123152011/Fabloom-Plus/releases"><img alt="GitHub 发行版" src="https://img.shields.io/github/v/release/aini123152011/Fabloom-Plus?label=release&color=087e70"></a>
  <a href="https://www.npmjs.com/package/@zzqbiv05cx/fabloom"><img alt="npm 最新正式版" src="https://img.shields.io/npm/v/%40zzqbiv05cx%2Ffabloom?label=npm&color=cb3837"></a>
  <a href="https://github.com/aini123152011/Fabloom-Plus/actions/workflows/publish.yml"><img alt="构建与安装测试" src="https://github.com/aini123152011/Fabloom-Plus/actions/workflows/publish.yml/badge.svg?branch=main"></a>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> · <a href="#多客户端接入">Agent 接入</a> · <a href="docs/guide.md">使用手册</a> · <a href="docs/guide.md#命令和工具">CLI 命令</a>
</p>

Fabloom-Plus 是一个本地硬件工程工作台。你可以让 Agent 在 **KiCad 10** 或 **嘉立创 EDA 专业版** 中修改设计，再用独立导出的网表、原生 ERC 和 DRC、板面图与改版差异复核结果。选型时可以把库存、包装、阶梯单价和上料费算进整批成本。

## 快速开始

准备 Node.js 18.17+ 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。已有带 `venv` 和 `pip` 的 Python 3.12+ 也可以直接使用。首次启动需要联网安装按哈希锁定的依赖。

在目标工作区安装命令行工具并选择客户端。

```sh
npm install -g @zzqbiv05cx/fabloom@latest
fabloom init
```

安装器预选已检测到的客户端。用 <kbd>↑</kbd> <kbd>↓</kbd> 移动，<kbd>空格</kbd> 切换，<kbd>Enter</kbd> 确认。指定客户端可直接运行 `fabloom init --codex --zcode`。临时运行用 `npx @zzqbiv05cx/fabloom@latest init`。

重新打开工作区后，直接向助手描述要做的产品和本轮目标。

> 用 Fabloom 在 products/sensor 创建桌面温湿度计，首版只做硬件。用 USB-C 供电，单板物料控制在 35 元内，先比较两种显示方案。

工作区一次安装 13 个技能。`fabloom-design` 按任务选择技能，探索方案时调用 `fabloom-brainstorm`。新产品默认只启用硬件。以后要交付固件时，在该产品中启用即可。下一次打开工作区可以说“继续温湿度计，这次只检查 PCB”。

下列命令适用于当前源码构建的 CLI。使用仓库源码时在命令前加 `uv run`。`@latest` 指向 npm 当前正式版。

```sh
fabloom modules list products/sensor
fabloom modules enable products/sensor firmware
fabloom continue products/sensor --only hardware
fabloom context products/sensor --stage pcb --only hardware
```

`fabloom continue` 在产品目录里恢复任务，列出变更、待复查项和读取上下文的命令。用 `fabloom doctor` 检查工具，用 `fabloom status` 检查工作区安装。[产品范围和单次任务](docs/guide.md#产品范围和单次任务) · [方案探索与任务交接](docs/guide.md#方案探索与任务交接)

## 从手册到布线

在产品 `datasheets/` 放入原厂 PDF，用 `datasheet` 定位版本、引脚表和电气参数。通过 `contracts/constraints.json` 绑定具体型号、手册摘要、页码和原文。`validate` 对照原生网表检查引脚复用、方向、启动和电气裕量，`layout` 读取实际铜层检查载流、压降与回流。`simulate` 可扫描电源负载和阻容公差。[操作示例与模型范围](docs/guide.md#手册与工程约束)

假设你的工程位于 `products/sensor`，已准备好原厂手册、工程契约和仿真输入，可以按实际文件名和页码运行下列命令。

```powershell
fabloom datasheet products/sensor SDA --filename sensor.pdf
fabloom constraints products/sensor
fabloom simulate products/sensor transient
fabloom report products/sensor dist/review.html
```

`extract-datasheet` 输出带表头、页码、原行和物理脚的待核草案；`draft-contracts` 可从已保存原生工程自动起草跨端契约与原理图分区建议。`compare-parts` 在已声明工况下复算候选供电和额定值，按可行方案的含费整批成本评分。`compose` 预览单页模块实例并支持自动生成虚线分区框，`schematic-layout` 检查原理图分区框、分隔线、分页密度、标签拥挤与电源朝向，KiCad 用 `render --side schematic --zones` 按分区裁图，手工导出整图核对版本后用 `render --confirm-export` 登记，`revise-board` 可以从指定位置中筛选较短的连线。离线报告内嵌审图预览并联动位号、焊盘中心和装配清单，展示产品的实测判据。首次导出请选新文件名，`report` 与 `assess` 共用验收结果。版面等检查失败时退出码为 1，只有缺实测等证据待补时退出码为 2。[操作手册](docs/guide.md#新建与改版)

> [!TIP]
> 也可以从 [GitHub Releases](https://github.com/aini123152011/Fabloom-Plus/releases/latest) 下载 `.tgz` 或 Python wheel。使用本地压缩包启动的命令见 [安装手册](docs/guide.md#windows-快速开始)。

## 多客户端接入

支持 27 个具名客户端和一个通用入口。以下命令适用于已全局安装 `fabloom` 的工作区。

| 想做什么 | 命令 |
| --- | --- |
| 查看检测结果与技能目录 | `fabloom agents` |
| 预览 Codex 和 ZCode 的变更 | `fabloom setup --codex --zcode --dry-run` |
| 安装指定客户端 | `fabloom setup -a codex,zcode,claude-code,cursor` |
| 给已有工作区追加客户端 | `fabloom setup` |
| 预览当前版本的升级内容 | `fabloom update --dry-run` |
| 新建硬件产品 | `fabloom init products/sensor` |
| 新建含固件的产品 | `fabloom init products/controller --module firmware` |

安装器按所选客户端写入技能和工程经验。多个客户端共用同一技能目录时只安装一份。运行 `fabloom update --dry-run` 可预览文件变更。[完整客户端表与升级说明](docs/guide.md#多客户端接入)

## 从源码运行

按工程需要从官网下载相应工具。KiCad 10 用户运行 `fabloom doctor --profile kicad` 检查 `kicad-cli`。嘉立创 EDA 专业版用户可运行 `fabloom doctor --profile easyeda` 检查 `lceda-pro` 和编辑器连接状态。[KiCad 官方下载](https://www.kicad.org/download/) · [嘉立创 EDA 专业版](https://pro.lceda.cn/)

用官方编辑器保存原理图和 PCB，Fabloom 读取原生文件，核验网表和改版结果。电路仿真需要 Ngspice。[操作手册](docs/guide.md#官方工具)

国内询价优先使用嘉立创开放平台。配置应用后，用 `price C17414` 查单料，`refresh-prices <工程> --online` 刷新整份 BOM，`pcb-price <工艺文件>` 查询裸板费用。`optimize-cost <工程> --target 35 --online` 按单板物料目标核算差额、阶梯价和降本空间。本地报价仍可通过 `--quotes` 导入。[询价配置与成本核算](docs/guide.md#采购与制造)

```sh
git clone https://github.com/aini123152011/Fabloom-Plus.git
cd Fabloom-Plus
uv sync --locked
uv run fabloom doctor
uv run fabloom init products/sensor
uv run fabloom continue products/sensor
```

[架构与目录](docs/architecture.md) · [功能核查](docs/design-audit.md) · [开发与验证](docs/guide.md#开发与验证) · [发布流程](docs/guide.md#软件发布) · [问题反馈](https://github.com/aini123152011/Fabloom-Plus/issues)
