# Fabloom-Plus

[![npm 正式版](https://img.shields.io/npm/v/%40zzqbiv05cx%2Ffabloom?label=npm&color=cb3837)](https://www.npmjs.com/package/@zzqbiv05cx/fabloom) [![GitHub Release](https://img.shields.io/github/v/release/aini123152011/Fabloom-Plus?label=release&color=087e70)](https://github.com/aini123152011/Fabloom-Plus/releases/latest) [![构建与测试](https://github.com/aini123152011/Fabloom-Plus/actions/workflows/publish.yml/badge.svg?branch=main)](https://github.com/aini123152011/Fabloom-Plus/actions/workflows/publish.yml)

**Fabloom-Plus 是面向 KiCad 10 和嘉立创 EDA 专业版的本地硬件工程工作台。** 在 Codex、Claude Code、Cursor、ZCode 等客户端里，你可以让 AI 助手查原厂手册、核对原理图和 PCB、估算整批采购费用，或复查投板文件。

助手通过 Fabloom CLI 读取工程、调用官方工具。规格、设计决策、任务和检查记录都保存在产品目录里。换一个客户端打开同一工作区，也能查到上次为什么选这颗芯片、后来改过哪些连接、还有哪些测试待做。

[快速开始](#快速开始) · [设计与改版](#设计与改版) · [成本核算](#成本核算) · [工程交接](#工程交接) · [使用手册](docs/guide.md) · [命令索引](docs/guide.md#命令和工具)

## 快速开始

准备 Node.js 18.17+ 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。已有带 `venv` 和 `pip` 的 Python 3.12+ 时，也可以直接搭配 Node.js 使用。首次启动会联网安装运行依赖。

在准备存放硬件产品的工作区根目录运行一次安装器。

```sh
npx @zzqbiv05cx/fabloom@latest init
```

安装器会预选检测到的客户端。用方向键移动、空格切换、回车确认。重新打开工作区后，直接把需求交给助手。

> 用 Fabloom 在 products/fan 创建一块 USB-C 供电的双路 5 V 风扇控制板。首版只做硬件，打样 5 块，每块板的物料预算是 35 元。先比较两路风扇同时启动和错峰启动的供电要求，列出还需要我确认的参数。

经常在终端操作时，可以全局安装 CLI。临时调用时，将下文命令中的 `fabloom` 替换为 `npx @zzqbiv05cx/fabloom@latest`。

```sh
npm install -g @zzqbiv05cx/fabloom@latest
fabloom doctor --profile core
fabloom status
```

`doctor` 检查内置技能和工程规则，`status` 列出当前工作区已接入的客户端、已安装版本和文件冲突。[Windows 安装说明](docs/guide.md#windows-快速开始) · [支持的客户端](docs/guide.md#多客户端接入)

## 设计与改版

以这块风扇控制板为例，同一个产品可以在不同阶段交给助手处理。

| 交给助手的任务 | 可以复核的结果 |
| --- | --- |
| 比较两种启动方式 | 按供电能力、启动电流和功耗预算比较候选方案，列出缺少的风扇参数和选型依据。[方案评估](docs/guide.md#方案探索与任务交接) |
| 确认风扇测速信号能否直连主控 | 在原厂 PDF 中定位引脚表和电压限值，按已确认的电气约束核对原生网表、引脚复用和启动状态。[手册与电气检查](docs/guide.md#手册与工程约束) |
| 把 USB-C 从前沿移到后沿 | 改版前保存快照，改版后比较器件位置和连接，结合板面图复查电源走线、回流和开孔位置。[快照与改版](docs/guide.md#新建与改版) |
| 确认工厂拿到的是最新一版 | 对照当前工程复验 Gerber、钻孔、BOM 和贴片坐标。复验通过且板框可定位时，可在离线报告里按位号查找器件。[制造复验](docs/guide.md#采购与制造) · [报告与实测](docs/guide.md#实物验收与复测) |

### 选择 EDA 工具

在本机安装对应的官方软件。`fabloom init` 配置工作区，`fabloom init <产品目录>` 创建产品。手动建产品时，给它一个新目录或空目录，按所用编辑器选择一行。

| 编辑器 | 新建产品 | 检查工具 |
| --- | --- | --- |
| [KiCad 10](https://www.kicad.org/download/) | `fabloom init products/fan` | `fabloom doctor --profile kicad` |
| [嘉立创 EDA 专业版](https://pro.lceda.cn/) | `fabloom init products/fan --eda easyeda` | `fabloom doctor --profile easyeda` |

KiCad 工程保存后，Fabloom 通过 `kicad-cli` 导出网表并运行 ERC 和 DRC。嘉立创工程在专业版里执行原生检查，再由 Fabloom 核对 ENET 网表、工程归档和检查结果。需要扫描负载或阻容公差时，启用 `simulation` 模块并安装 Ngspice。[官方工具配置](docs/guide.md#官方工具) · [嘉立创工程接入](docs/guide.md#嘉立创-eda-专业版)

## 成本核算

**单板 BOM 计入实际装用的器件，整批采购按实际需要购买的数量计价。** 假设每块板用 2 个风扇连接器，单价 0.80 元，最少买 20 个。打样 5 块只用 10 个，单板装用成本是 1.60 元，采购却要花 16 元，分摊到每块样板是 3.20 元。

准备好工程网表和 `sourcing.json` 报价清单后，可以用同一份报价比较打样 5 块和生产 100 块的成本。

```sh
fabloom cost products/fan --quantity 5 --also 100 --bom-budget 35
```

Fabloom 会按备料损耗、起订量、包装倍数和阶梯价计算采购额。配置嘉立创开放平台后可查询国内商城与贴片仓的价格、库存，也可导入本地报价。上料费、裸板、加工和运费按批次计入。报价有缺项时，查看 `known_total` 和 `missing`，分别核对已知小计和待询项。[国内询价](docs/guide.md#嘉立创国内询价) · [成本目标与降本分析](docs/guide.md#成本目标与降本分析)

## 工程交接

工作区一次安装 13 个技能，由 `fabloom-design` 按任务调用。**新产品默认只做硬件。** 同一工作区里的不同产品可以分别启用仿真、固件、外壳和上位机。

> 继续风扇控制板。我手动移动了 USB-C，这次只检查 PCB。列出上次交接后变动的文件、需要重做的检查，以及还有效的测试记录。

在终端也可以限定这次工作的范围。

```sh
fabloom continue products/fan --only hardware
fabloom context products/fan --stage pcb --only hardware
```

`continue` 返回当前任务、文件变化和待复查项。`context` 读取指定阶段的规格、规则与工程资料。`--only` 仅对当前命令生效。

当产品确定要交付固件时，运行 `fabloom modules enable products/fan firmware`。Fabloom 会更新 `product.json` 并补齐固件目录和引脚表。以后用 `modules disable` 停用模块时，已有文件、任务和实测记录都会保留。[产品范围](docs/guide.md#产品范围和单次任务) · [变更影响与阶段自检](docs/guide.md#任务上下文变更影响和阶段自检)

## 维护与开发

- 给已有工作区增加客户端时运行 `fabloom setup`。升级全局 CLI 后，在各工作区用 `fabloom update --dry-run` 预览文件变动，确认后运行 `fabloom update`。[升级、修复与卸载](docs/guide.md#日常维护)
- 从源码开发时，在仓库根目录运行 `uv sync --locked`，再用 `uv run fabloom --help` 查看命令。技能源文件位于 `skills/`，Python 核心位于 `src/fabloom/`。[架构与目录](docs/architecture.md) · [开发与验证](docs/guide.md#开发与验证) · [问题反馈](https://github.com/aini123152011/Fabloom-Plus/issues)
