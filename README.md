<h1 align="center">Fabloom-Plus</h1>

<p align="center"><strong>让 AI 助手在本地硬件工程中核对电路、估算成本、追踪改版。</strong></p>

<p align="center">
  <a href="https://github.com/aini123152011/Fabloom-Plus/releases"><img alt="GitHub 发行版" src="https://img.shields.io/github/v/release/aini123152011/Fabloom-Plus?label=release&color=087e70"></a>
  <a href="https://www.npmjs.com/package/@zzqbiv05cx/fabloom"><img alt="npm 最新正式版" src="https://img.shields.io/npm/v/%40zzqbiv05cx%2Ffabloom?label=npm&color=cb3837"></a>
  <a href="https://github.com/aini123152011/Fabloom-Plus/actions/workflows/publish.yml"><img alt="构建与安装测试" src="https://github.com/aini123152011/Fabloom-Plus/actions/workflows/publish.yml/badge.svg?branch=main"></a>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> · <a href="#产品与任务">产品与任务</a> · <a href="docs/guide.md">使用手册</a> · <a href="docs/guide.md#命令和工具">命令索引</a> · <a href="docs/architecture.md">项目架构</a>
</p>

Fabloom-Plus 把 Codex、Claude Code、Cursor、ZCode 等 AI 助手接入 **KiCad 10** 和 **嘉立创 EDA 专业版** 工程。你用自然语言描述目标，助手通过 Fabloom CLI 读取工程文件、调用官方工具，把设计决策、检查结果和待办保存在产品目录里。换个客户端也可以接着做。

> 把 USB-C 从板子前沿移到后沿。先核对外壳开孔、天线净空和走线，再列出需要改动的器件。按打样 5 块、量产 100 块分别估算采购费用。

## 能用它解决什么问题

| 工程问题 | Fabloom 提供的依据 |
| --- | --- |
| 两个方案哪个能满足预算？ | 按供电、功耗、板框和成本目标比较方案，列出硬性冲突与待确认项。[方案评估](docs/guide.md#方案探索与任务交接) |
| 换一颗芯片会影响哪些引脚？ | 从原厂 PDF 提取带页码的引脚表草案，结合已确认的引脚定义和原生网表，检查复用、启动状态和电气裕量。[手册与约束](docs/guide.md#手册与工程约束) |
| 改过的 PCB 还有哪些地方要查？ | 对照改版前的快照检查连接、布局与走线，结合 ERC、DRC 和分区图定位需要目视复核的位置。[改版与审图](docs/guide.md#新建与改版) |
| 单板 BOM 达标，为什么整批还会超支？ | 通过嘉立创开放平台查询国内价格和库存，按起订量、包装倍数、阶梯价及上料费核算整批支出，列出缺价项。[询价与成本](docs/guide.md#采购与制造) |
| 投板文件对应哪一版设计？ | 复核 Gerber、钻孔、BOM 和贴片坐标。制造资料通过核验后，可在离线报告中按位号定位器件，查看对应版本的实测记录。[制造与验收](docs/guide.md#实物验收与复测) |

## 快速开始

选择一种安装方式。想试用下文的产品模块和任务接续命令，可以直接安装当前源码版。

**npm 正式版**需要 Node.js 18.17+，以及 [uv](https://docs.astral.sh/uv/getting-started/installation/) 或带有 venv 和 pip 的 Python 3.12+。首次启动会联网安装运行依赖。若版本显示为 `1.0.0`，请参阅 [1.0.0 使用说明](https://github.com/aini123152011/Fabloom-Plus/tree/v1.0.0#快速开始)。

```sh
npm install -g @zzqbiv05cx/fabloom@latest
fabloom --version
```

**当前源码版**（`1.2.0`）可用 Git 和 uv 安装。安装后运行 `fabloom --version` 确认终端使用的版本。

```sh
git clone https://github.com/aini123152011/Fabloom-Plus.git
uv tool install --python 3.12 ./Fabloom-Plus
```

安装后，在存放硬件产品的目录中**接入工作区**。用方向键移动、空格选择客户端、回车确认。也可以用 `fabloom init --codex --zcode` 直接指定客户端。

```sh
fabloom init
fabloom status
```

重新打开工作区，向助手描述产品和这次要做的事。

> 用 Fabloom 在 products/sensor 创建一款 USB-C 供电的桌面温湿度计。首版只做硬件，单板物料预算 35 元。先比较常亮屏和按键唤醒两种方案，把缺少的报价列出来。

## 产品与任务

`fabloom init` 为当前工作区安装技能，`fabloom init products/sensor` 在新目录或空目录创建产品。默认使用 KiCad，嘉立创 EDA 专业版工程在创建时加 `--eda easyeda`。

**安装全部 13 个技能后，新产品默认只启用硬件。** `fabloom-design` 根据当前任务选择技能。需要仿真、固件、外壳或上位机时，再为相应产品启用模块。

| 想做什么 | 在工作区运行 |
| --- | --- |
| 查看产品已启用的模块 | `fabloom modules list products/sensor` |
| 把固件纳入交付范围 | `fabloom modules enable products/sensor firmware` |
| 这次只继续硬件任务 | `fabloom continue products/sensor --only hardware` |
| 只读取 PCB 阶段的硬件资料 | `fabloom context products/sensor --stage pcb --only hardware` |
| 停用固件、外壳和上位机，保留已有文件与任务 | `fabloom modules disable products/sensor firmware enclosure companion` |

`modules` 把交付范围保存在 `product.json`。`--only` 只对当前命令生效。下次打开产品目录时，运行 `fabloom continue` 可以查看上次交接后的改动、待复查项和下一步要读取的资料。[模块与任务范围](docs/guide.md#产品范围和单次任务)

## 工具与文档

核心环境可用 `fabloom doctor --profile core` 检查。绘图时使用相应的官方编辑器，电路仿真按需安装 Ngspice。

- **KiCad 10** 用 `fabloom doctor --profile kicad` 检查 `kicad-cli`，保存工程后可导出网表并运行原生检查。[KiCad 下载](https://www.kicad.org/download/)
- **嘉立创 EDA 专业版** 用 `fabloom doctor --profile easyeda` 检查 `lceda-pro` 和编辑器连接。在专业版中执行 ERC、DRC，导出 ENET 网表和工程归档供 Fabloom 复核。[专业版下载](https://pro.lceda.cn/) · [工程接入](docs/guide.md#嘉立创-eda-专业版)

[客户端配置](docs/guide.md#多客户端接入) · [升级与卸载](docs/guide.md#日常维护) · [功能核查](docs/design-audit.md) · [开发与验证](docs/guide.md#开发与验证) · [发行流程](docs/guide.md#软件发布) · [反馈问题](https://github.com/aini123152011/Fabloom-Plus/issues)
