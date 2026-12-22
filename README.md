<div align="center">

# Fabloom-Plus

### 让 AI 真正按硬件工程规范画板、算账、验制造——不止会“生成”，更能直接“投板”

面向 **KiCad 10** 与 **嘉立创 EDA 专业版** 的本地 AI 硬件工程工作台<br>
内置 **13 项专业硬件技能** · 接入 **27+ 主流 AI 客户端** · 驱动真实原生 EDA、仿真与国内现货核价

[![npm 正式版](https://img.shields.io/npm/v/%40zzqbiv05cx%2Ffabloom?label=npm&color=cb3837)](https://www.npmjs.com/package/@zzqbiv05cx/fabloom)
[![GitHub Release](https://img.shields.io/github/v/release/aini123152011/Fabloom-Plus?label=release&color=087e70)](https://github.com/aini123152011/Fabloom-Plus/releases/latest)
[![构建与测试](https://img.shields.io/github/actions/workflow/status/aini123152011/Fabloom-Plus/publish.yml?branch=main&label=CI)](https://github.com/aini123152011/Fabloom-Plus/actions/workflows/publish.yml)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776ab)](pyproject.toml)
[![EDA Support](https://img.shields.io/badge/EDA-KiCad%2010%20%7C%20EasyEDA%20Pro-0f766e)](#双-eda-引擎与多客户端支持)

**简体中文** | [English](README_EN.md)

[为什么是 Fabloom-Plus](#-为什么是-fabloom-plus) · [真实投板案例](#-真实投板案例fabloom-buddy-v020) · [3 分钟上手](#-3-分钟快速上手) · [13 项技能全景](#-13-项内置专业技能) · [完整使用手册](docs/guide.md)

</div>

<br>

<table>
  <tr>
    <td width="58%" align="center">
      <a href="docs/assets/buddy-020-schematic.png">
        <img src="docs/assets/buddy-020-schematic.png" alt="Fabloom Buddy v0.2.0 嘉立创原生单页原理图" width="100%" />
      </a>
      <sub><b>单页 A3 六区原理图</b>（嘉立创 EDA 专业版原生绘制 · ERC 0 错）</sub>
    </td>
    <td width="42%" align="center">
      <a href="docs/assets/buddy-020-pcb-front.png">
        <img src="docs/assets/buddy-020-pcb-front.png" alt="Fabloom Buddy v0.2.0 四层沉金 PCB 正面" width="100%" />
      </a>
      <sub><b>55 × 55 mm 四层沉金 PCB</b>（DRC 0 错 · USB 91.2 Ω · 0 丝印冲突）</sub>
    </td>
  </tr>
</table>

<p align="center">
  <i>上图为使用 Fabloom-Plus 在本地从零完成并实际投板的 <b>Fabloom Buddy v0.2.0</b>（ESP32-S3 语音机器人四层主板）。</i>
</p>

---

## ⚡ 为什么是 Fabloom-Plus？

直接让通用 AI 改原理图或写脚本，往往“看着很像，打出来必翻车”——引脚靠猜、连线有飞线、丝印压焊盘、算成本漏掉起订量，换个窗口又全忘了。

**Fabloom-Plus 把硬件工程的硬门禁、原生 EDA 工具链和真实供应链数据，直接装进你的 AI 编程客户端里：**

| 裸用通用 AI 做硬件的痛点 | 使用 Fabloom-Plus 之后 |
| --- | --- |
| **凭记忆猜芯片引脚与封装**，拿到板子直接冒烟 | 强制读取原厂 PDF 手册并绑定修订版与物理页引文，对照原生符号逐脚核验 |
| **只吐代码不看图**，ERC/DRC 报错、死线和丝印重叠全靠人肉擦屁股 | 驱动 KiCad 10 / 嘉立创原生 ERC & DRC + 自动导出高清单页与板面渲染图执行视觉审计 |
| **纸面 BOM 幻觉**，打样才发现起订量、包装倍数、扩展库和换料费超预算 | 接入嘉立创国内实时库存、阶梯价与起订包装，自动区分单板 BOM 与整批采购账单 |
| **改版牵一发动全身**，手动挪完接口后旧证据全部失效 | 改版前自动保存快照，改版后追溯位置与网表差异、标出需重做的检查项 |
| **换客户端 / 隔天继续就失忆**，不知道当初为什么选这颗芯片 | 规格、契约、决策、检查记录与实测结果全部沉淀在产品目录，跨客户端无缝接续 |
| **硬件、仿真、固件、外壳各写各的**，引脚和机械尺寸打架 | 单一工程契约驱动；默认聚焦硬件，按需一键启用仿真、固件、外壳和上位机模块 |

---

## 🧭 端到端硬件工程闭环

你只需要在熟悉的 AI 客户端里描述需求，入口技能 `fabloom-design` 会自动调度对应阶段技能并调用本地 CLI 与官方工具完成真实验证：

```mermaid
flowchart LR
    A["1. 需求与预算收敛<br/>fabloom-brainstorm"] --> B["2. 手册引文与电气契约<br/>datasheet + electrical"]
    B --> C["3. 原生原理图与 PCB<br/>KiCad 10 / 嘉立创 EDA Pro"]
    C --> D["4. 原生校验与视觉审图<br/>ERC / DRC / 渲染看图"]
    D --> E["5. 实时库存与整批核价<br/>fabloom-sourcing"]
    E --> F["6. 制造复验与首件实测<br/>Gerber / BOM / CPL / 验收"]

    C -. "按需启用整机模块" .-> G["仿真 Ngspice · 固件 · 外壳 · 上位机"]
    F -. "改版 / 手工修改后接续" .-> H["快照对比与影响分析<br/>fabloom-continue"]
```

---

## 🏆 真实投板案例：Fabloom Buddy v0.2.0

不同于纸上谈兵的玩具示例，我们在真实项目中用 Fabloom-Plus 完成了 **Fabloom Buddy v0.2.0**（ESP32-S3 桌面语音机器人主板）的 **KiCad 10** 与 **嘉立创 EDA 专业版** 双原生设计与投板复核：

| 工程验收维度 | 实测结果 |
| --- | --- |
| **板型与叠层** | `55 × 55 mm`，R3 圆角，四层 FR-4（1.6 mm），`JLC04161H-3313` 叠层，沉金工艺 |
| **双端网表一致性** | KiCad 10 与嘉立创 EDA 原生工程 **177 个逻辑引脚 / 37 个有效网络** 逐脚核对 100% 一致 |
| **原生检查与视觉审计** | 原生 ERC **0 错误** · 原生 DRC **0 错误** · 未连接飞线 **0 条** · 丝印压焊盘/过孔 **0 处** |
| **USB 差分与信号完整性** | 顶层差分 `0.16 / 0.24 mm` 参考完整 L2 地平面，二维电磁计算 **91.2 Ω**（省去 ¥200 高精阻抗管控费） |
| **电路边界仿真** | Ngspice 覆盖 5 V 母线、3.3 V 降压轨（3.129～3.367 V）与缓启动 EN 上电时序边界验证 |
| **现货核价与制造交付** | 立创商城广东/江苏仓 26 种料号现货覆盖 5 套，Gerber / BOM / CPL 制造包复验通过并已进入实板下单 |

<details>
<summary>点击查看 Fabloom Buddy v0.2.0 PCB 背面渲染图（L4 辅助走线与完整回流布局）</summary>
<p align="center">
  <img src="docs/assets/buddy-020-pcb-back.png" alt="Fabloom Buddy v0.2.0 四层沉金 PCB 背面" width="420" />
</p>
</details>

---

## 🚀 3 分钟快速上手

### 环境准备
- **运行环境**：Node.js 18.17+ 与 [uv](https://docs.astral.sh/uv/getting-started/installation/)（若本机已有带 `venv` 和 `pip` 的 Python 3.12+，也可直接搭配 Node.js 使用）。
- **官方 EDA（按需二选一或双装）**：[KiCad 10](https://www.kicad.org/download/) 或 [嘉立创 EDA 专业版](https://pro.lceda.cn/)。

### 第 1 步：在你的硬件工作区初始化 Fabloom-Plus

```sh
npx @zzqbiv05cx/fabloom@latest init
```

安装器会自动检测本机已安装的 AI 客户端（方向键移动、空格勾选、回车确认），一次性安装 13 项技能与工程规则。首次运行会自动安装 Python 运行依赖。

### 第 2 步：重启 AI 客户端，直接用自然语言提需求

打开工作区后，把下面任意一句发给你的 AI 助手即可开干：

> **🆕 从零设计一块新板**
> 用 Fabloom 在 `products/fan` 创建一块 USB-C 供电的双路 5 V 风扇控制板。首版只做硬件，打样 5 块，单板物料预算 35 元。先比较两路同时启动与错峰启动的供电方案，并列出需要我确认的参数。

> **🛠️ 手动改完板子，让 AI 精准复查**
> 继续 `products/fan`。我手动把 USB-C 从前沿挪到了后沿，这次只复核 PCB：列出上次交接后变动的文件、需要重做的检查，以及哪些旧测试记录仍然有效。

> **💰 核算打样与小批量真实成本并降本**
> 核对 `products/fan` 打样 5 块与量产 100 块的真实采购账单（含起订量、包装倍数与国内现货库存），如果单板超出 35 元预算，给出不影响电气指标的降本替代方案。

### 第 3 步：高频终端命令（可选全局安装）

需要经常在终端直接检查环境、核价或接续任务时，推荐全局安装 CLI：

```sh
npm install -g @zzqbiv05cx/fabloom@latest
fabloom doctor --profile core   # 检查内置技能、规则与环境健康
fabloom status                  # 查看当前工作区接入的客户端、版本与文件状态
```

> 详细安装排查请参阅 [Windows 快速开始](docs/guide.md#windows-快速开始) 与 [命令和工具索引](docs/guide.md#命令和工具)。

---

## 双 EDA 引擎与多客户端支持

### 原生双 EDA 支持

Fabloom-Plus 不造封闭格式，全程读写原生工程文件并调用官方工具链验真：

| EDA 编辑器 | 新建产品命令 | 环境自检 | 核心能力 |
| --- | --- | --- | --- |
| **[KiCad 10](https://www.kicad.org/download/)** | `fabloom init products/my-board` | `fabloom doctor --profile kicad` | 通过 `kicad-cli` 导出真实网表、运行原生 ERC/DRC、生成高清单页与板面渲染图、复验制造包 |
| **[嘉立创 EDA 专业版](https://pro.lceda.cn/)** | `fabloom init products/my-board --eda easyeda` | `fabloom doctor --profile easyeda` | 通过官方本地接口驱动原生编辑器、核对 ENET 网表与 `.epro2` 归档、支持原生工程打样流程 |

> 详情见 [官方工具配置](docs/guide.md#官方工具) 与 [嘉立创 EDA 专业版接入](docs/guide.md#嘉立创-eda-专业版)。

### 开箱即用：支持 27+ AI 编程客户端

一次初始化即可同步接入多个客户端，换工具打开同一目录也能无缝接力：

`Codex` · `Claude Code` · `Cursor` · `Antigravity` · `Gemini CLI` · `VS Code / GitHub Copilot` · `Windsurf` · `Cline` · `Roo Code` · `OpenCode` · `Qwen Code` · `Trae / Trae CN` · `ZCode` · `Zed` · `Kimi Code CLI` · `通义灵码` · `CodeBuddy` · `Qoder` · `Kiro` · `Augment Code` · `Amp` · `Continue` · `Devin` · `Factory Droid` · `Kilo Code` · `GitHub Copilot CLI` · `通用 Agent Skills`

> 查看各客户端技能发现目录与多端协作方式：[多客户端接入](docs/guide.md#多客户端接入)。

---

## 🛠️ 13 项内置专业技能

工作区默认安装全部 13 项技能，由 `fabloom-design` 按任务自动编排，无需手动记命令名：

### 核心硬件闭环（9 项，默认激活）

| 技能 | 负责阶段与核心职责 |
| --- | --- |
| `fabloom-design` | **总控入口**：从自然语言创建产品、管理交付范围、锁定工程契约与协调跨阶段改版 |
| `fabloom-brainstorm` | **方案探索**：把模糊想法收敛为可核算的技术路线、预算与验收判据 |
| `fabloom-datasheet` | **原厂手册**：下载与检索 PDF 引脚表/极限参数，绑定型号、修订版与物理页引文 |
| `fabloom-electrical` | **电气与引脚**：校验 MCU 引脚复用、启动偏置、外设冲突、供电电平与保护裕量 |
| `fabloom-schematic` | **原理图工程**：在 KiCad 10 / 嘉立创 EDA 中按功能区布图、校验网表、版面分区与 ERC |
| `fabloom-pcb` | **PCB 工程**：布局布线、铺铜与丝印整理，检查 EMC/ESD、参考地平面与 SI/PI 预算 |
| `fabloom-sourcing` | **选型与成本**：核验基础库/扩展库库存、起订量、阶梯价与不同批量下的性价比方案 |
| `fabloom-review` | **制造与实测**：复核改版差异、原生检查、视觉图面与制造包，归档首件实测与复测证据 |
| `fabloom-continue` | **交接与接续**：恢复中断任务、识别手工改动与过期证据、定位下一步可执行动作 |

### 整机扩展模块（4 项，按产品按需启用）

新产品默认只做硬件，避免无关上下文干扰；需要整机交付时随时开启，停用时保留全部已有文件与实测记录：

| 技能 | 对应模块 | 职责 |
| --- | --- | --- |
| `fabloom-simulation` | `simulation` | 准备 Ngspice 电源、RC、LED 或总线边界仿真并验收测量值 |
| `fabloom-firmware` | `firmware` | 按引脚契约编写、构建并验证嵌入式固件 |
| `fabloom-enclosure` | `enclosure` | 按板框、安装孔与外设包络设计、生成并校验 3D 实体外壳 |
| `fabloom-companion` | `companion` | 开发或验证配套上位机、串口或网络采集调试软件 |

```sh
# 按需开启模块（自动更新 product.json 并补齐对应目录与契约）
fabloom modules enable products/fan firmware
fabloom modules enable products/fan simulation
```

---

## 💰 硬核成本工程 & 🔄 无损工程交接

### 告别“纸面 BOM 幻觉”
很多设计纸面单价看似便宜，打样下单才发现最小起订量把预算直接翻倍——例如单价 ¥0.80、起订 20 个的连接器，打样 5 块只用 10 个，单板装用价是 ¥1.60，实际采购分摊到每块板却是 ¥3.20。

```sh
# 用同一份报价清单，同时对比打样 5 块与量产 100 块的真实整批账单
fabloom cost products/fan --quantity 5 --also 100 --bom-budget 35
```

Fabloom 会自动计入**备料损耗、最小起订量、包装倍数、阶梯价、扩展库与加工运费**；配置嘉立创开放平台后可直接拉取国内现货库存与实时报价，并对超预算项目输出降本替代建议。[国内询价](docs/guide.md#嘉立创国内询价) · [成本目标与降本分析](docs/guide.md#成本目标与降本分析)

### 改版不断档，证据可追溯
所有规格、契约、快照、检查报告与实测数据都留在本地产品目录内。手动在 EDA 里改动过板子，一条命令即可还原影响面：

```sh
fabloom continue products/fan --only hardware                 # 识别改动文件与过期检查，定位下一项任务
fabloom context products/fan --stage pcb --only hardware      # 拉取当前阶段所需规格、契约与工程上下文
```

配合 `fabloom report` 还能生成独立离线 HTML 复核报告，按位号查找器件、检视图面与实测签认记录。[任务交接与影响分析](docs/guide.md#任务上下文变更影响和阶段自检) · [实物验收与复测](docs/guide.md#实物验收与复测)

---

## 📚 文档导航、维护与参与贡献

| 文档 | 内容说明 |
| --- | --- |
| **[使用手册 (`docs/guide.md`)](docs/guide.md)** | Windows 安装、多客户端配置、KiCad / 嘉立创 EDA 接入、成本分析与完整 CLI 命令索引 |
| **[系统架构 (`docs/architecture.md`)](docs/architecture.md)** | 工作台模块划分、依赖与数据流、产品工程目录规范与验收流 |
| **[检查边界 (`docs/design-audit.md`)](docs/design-audit.md)** | 各项自动化检查的覆盖范围与人工/实测证据边界说明 |

### 日常维护与源码开发

- **增配客户端**：在工作区运行 `fabloom setup`
- **无痛升级**：全局更新 CLI 后，运行 `fabloom update --dry-run` 预览差异，确认后执行 `fabloom update`（[日常维护指南](docs/guide.md#日常维护)）
- **从源码开发**：在仓库根目录执行 `uv sync --locked` 后运行 `uv run fabloom --help`（技能位于 `skills/`，核心代码位于 `src/fabloom/`，详见 [开发与验证](docs/guide.md#开发与验证)）

---

<div align="center">

如果 **Fabloom-Plus** 帮你避开了一次硬件返工、省下了一笔打样冤枉钱，欢迎点一个 ⭐ **Star** 支持！<br>
遇到问题或有新的 EDA / 工艺需求，欢迎前往 [GitHub Issues](https://github.com/aini123152011/Fabloom-Plus/issues) 交流反馈。

</div>
