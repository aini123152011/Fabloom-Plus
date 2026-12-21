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

在要接入 Agent 的项目目录中运行一次安装器。

```sh
npx @zzqbiv05cx/fabloom@latest init
```

用 <kbd>↑</kbd> <kbd>↓</kbd> 移动，<kbd>空格</kbd> 切换选择，<kbd>Enter</kbd> 确认。安装器会预选已检测到的客户端。重新打开工作区后，可以向助手提出第一个请求。

> 使用 `fabloom-design`，运行 `fabloom rules --stage pcb` 查看 PCB 阶段的规则。列出去耦距离、线宽和需要人工复核的项目，说明每一项需要哪些工程文件。

经常使用 CLI 时，可以全局安装并检查工作区技能。

```sh
npm install -g @zzqbiv05cx/fabloom@latest
fabloom doctor
fabloom status
```

`doctor` 在本地核对内置技能和 PCB 规则。默认安装提供 13 个技能及 CLI，Agent 可直接执行命令。`@latest` 指向 npm 当前正式版。[对照设计方案的功能核查](docs/design-audit.md)

## 从手册到布线

在产品 `datasheets/` 放入原厂 PDF，用 `datasheet` 定位版本、引脚表和电气参数。通过 `contracts/constraints.json` 绑定具体型号、手册摘要、页码和原文。`validate` 对照原生网表检查引脚复用、方向、启动和电气裕量，`layout` 读取实际铜层检查载流、压降与回流。`simulate` 可扫描电源负载和阻容公差。[操作示例与模型范围](docs/guide.md#手册与工程约束)

假设你的工程位于 `products/sensor`，已准备好原厂手册、工程契约和仿真输入，可以按实际文件名和页码运行下列命令。

```powershell
fabloom datasheet products/sensor SDA --filename sensor.pdf
fabloom constraints products/sensor
fabloom simulate products/sensor transient
fabloom report products/sensor dist/review.html
```

`extract-datasheet` 输出带表头、页码、原行和物理脚的待核草案；`draft-contracts` 可从已保存原生工程自动起草跨端契约与原理图分区建议。`compare-parts` 在已声明工况下复算候选供电和额定值，按可行方案的含费整批成本评分。`compose` 预览单页模块实例并支持自动生成虚线分区框，`schematic-layout` 检查原理图分区框、分隔线、分页密度、标签拥挤与电源朝向，`render --side schematic --zones` 按分区裁出高清局部图，`revise-board` 可以从指定位置中筛选较短的连线。离线报告内嵌审图预览并联动位号、焊盘中心和装配清单，展示产品的实测判据。首次导出请选新文件名，`report` 与 `assess` 共用验收结果。版面等检查失败时退出码为 1，只有缺实测等证据待补时退出码为 2。[操作手册](docs/guide.md#新建与改版)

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
| 新建含固件、仿真和外壳目录的产品 | `fabloom init products/sensor --full` |

安装器按所选客户端写入技能和工程经验。多个客户端共用同一技能目录时只安装一份。运行 `fabloom update --dry-run` 可预览文件变更。[完整客户端表与升级说明](docs/guide.md#多客户端接入)

## 从源码运行

按工程需要从官网下载相应工具。KiCad 10 用户运行 `fabloom doctor --profile kicad` 检查 `kicad-cli`。嘉立创 EDA 专业版用户可运行 `fabloom doctor --profile easyeda` 检查 `lceda-pro` 和编辑器连接状态。[KiCad 官方下载](https://www.kicad.org/download/) · [嘉立创 EDA 专业版](https://pro.lceda.cn/)

用官方编辑器保存原理图和 PCB，Fabloom 读取原生文件，核验网表和改版结果。`refresh-prices` 从本地报价生成采购快照。电路仿真需要 Ngspice。[操作手册](docs/guide.md#官方工具)

```sh
git clone https://github.com/aini123152011/Fabloom-Plus.git
cd Fabloom-Plus
uv sync --locked
uv run fabloom doctor
uv run fabloom init products/sensor --full
uv run fabloom context products/sensor
```

[工作台设计方案](Fabloom-Plus-设计方案.md) · [功能与重复项核查](docs/design-audit.md) · [开发与验证](docs/guide.md#开发与验证) · [发布流程](docs/guide.md#软件发布) · [问题反馈](https://github.com/aini123152011/Fabloom-Plus/issues)
