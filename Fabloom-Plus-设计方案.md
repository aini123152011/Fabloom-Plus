# Fabloom-Plus 设计方案

**产品定位：以 AI 为核心的软硬件产品研发工作台（AI Hardware Engineering Workbench）**

用户通过自然语言表达需求，AI 负责方案设计、器件选型、阅读手册、绘制原理图、PCB 布局布线、仿真验证、修正问题，以及后续固件、外壳和上位机开发。Fabloom-Plus 为 AI 提供专业知识、工具调用能力、工程约束和持续积累的设计经验。

首个开发里程碑要验证 AI 能否操作真实 EDA，生成可继续编辑的原生工程，并从保存后的文件中读回实际连接关系。后续每增加一个 Skill、一条规则或一个 MCP 工具，都要能在具体设计任务中验证其作用。

## 实施索引

| 范围 | 已落地的工程路径 | 验收依据 |
|---|---|---|
| 1.2.0 工作台 | 13 个工作区技能、41 个 CLI 命令与 24 个 MCP 工具，npm 与 Python 共用 Agent 多选菜单 | [安装、命令与接入](README.md) · [十一章功能核查与重复项分析](docs/design-audit.md) |
| 参数提取与替代复算 | 同页表头、章节、参数行和单位相互核对，供电和额定值代入原工况，按技术可行方案整批成本评分 | [三份原厂手册与候选对照测试](tests/test_evidence.py) |
| 单页复用与装配核对 | 按位号和网络映射复用单页模块，按实际焊盘估算候选走线长度，离线联动贴装位号和坐标 | [模块、布局及报告验证](tests/test_composition.py) |
| 手册与工况约束 | 原厂 PDF 版本与引文、物理引脚功能矩阵、供电与接口裕量、实布线宽与参考平面、EMC 和 SI/PI 初筛、Ngspice 角点扫描 | [工程约束与模型边界](docs/guide.md#手册与工程约束) |
| 多客户端分发 | npm 和 Python 两种入口，含 ZCode 在内的 15 个客户端写入项目配置，12 个客户端与通用入口导出 MCP 片段 | [客户端接入与升级](README.md#多客户端接入) |
| 原生绘图 | 单页绘图计划 → 暂存工程 → MCP 放置、接线、保存 → 独立 KiCad 进程导出 XML → 逐器件、逐引脚比对和 ERC | [绘图计划](examples/vbus-monitor.json) · [可编辑工程](examples/vbus-monitor/hardware/vbus-monitor.kicad_pro) |
| 验证支路 | 监测支路验证封装同步、两层布局、地铜、DRC、视觉复核、仿真及改版快照 | [用例规格](examples/vbus-monitor/spec.md) · [验收记录](examples/vbus-monitor/audit/review.md) |
| 整机与局部改版 | Climate C3 两层板，USB-C 从 14 mm 移至 17 mm，联动更新外壳开口，检查前后差异 | [产品规格](examples/climate/spec.md) · [改版证据](examples/climate/audit/revision/difference.json) |
| 选型与性价比 | 以电气、温升、引脚封装和库存为约束，按批量计算采购与上料成本，保留备选和待询项 | [选型依据](examples/climate/decisions.md) · [批量成本](examples/climate/audit/costs.json) |
| 双 EDA 与跨端开发 | 实际回读两套原生工程，交付固件、外壳、上位机、仿真和制造候选包 | [验收记录](examples/climate/audit/review.md) |
| 装配核对 | 比对两套 Gerber 的局部钢网，复验原生工程、契约、采购、钻孔、BOM 和 CPL | [专业版钢网](examples/climate/audit/easyeda/stencil.json) · [KiCad 制造包复验](examples/climate/audit/release.json) |
| 通用布局与改版 | 24 × 16 mm 双路指示板从空白 PCB 完成双层布局、走线和地铜，二次改版移动 R1、R2 并重接四段铜线 | [布局计划](examples/indicator-board.json) · [复核与制造](examples/indicator/audit/review.md) |
| 专业版写入回读 | 由原生归档导入独立副本，实际调整原理图文字和 PCB 丝印位置，保存、重载、逐图元核对，导出归档和制造层 | [修订副本](examples/climate/audit/easyeda-revision/candidate.epro2) · [原生检查](examples/climate/audit/easyeda-revision/checks.json) |
| 工程规则与故障注入 | 线段方向、独立转角、按角色线宽、去耦焊盘距离、晶振过孔、错料、无效附件与复测顺序 | [故障用例](tests/test_revision.py) · [工程经验](knowledge/lessons/board-origin-and-branches.md) |
| 单项替代成本比较 | 以基准网表为依据，排除技术未核准和短缺方案，比较含备料、套料和一次性费用的整批成本 | [千板比较](examples/climate/audit/alternatives.json) |
| 四层板与自动建模 | 四层采集板，按真实内层平面生成制造包，按异网净距选择折点，按网表和标称值生成两路 RC 模型 | [采样板复核](examples/sampler/audit/review.md) · [布线经验](knowledge/lessons/via-and-plane.md) |
| 专业版过孔改版 | 独立副本新增缝合孔，重铺铜，保存重载后逐孔精确核验 | [图面与检查](examples/climate/audit/easyeda-stitch/review.md) |
| 组合备料 | 互斥替代、整批备料与多供应商整单计费，演示数据单独标注 | [组合报价演算](examples/sampler/alternatives-scenario.json) |
| 实物验收与回流 | 根据工程版本生成实测模板，封存原始附件和复测链。三套产品当前均缺样板记录 | [整机验收](examples/climate/audit/assessment-rc1.json) · [指示板验收](examples/indicator/audit/assessment-rc1.json) · [采样板验收](examples/sampler/audit/assessment.json) |

1.0.0 为工作台软件正式版。软件按自动化测试、发行包安装和 MCP 握手结果验收。Climate C3 实际打板、装配、点亮和问题回流延期至样板到位后，实物验收状态以 `assess` 和原始记录为准。嘉立创专业版保留 U3 料号匹配警告。原版与 Next 用于工作流和架构参考，工作台可独立安装运行。

### 性价比纳入设计范围

选型先核验允许的输入、负载、精度、温升、启动状态、引脚、封装和可供数量。对通过核验的候选，在同一币种、数量和报价时间下比较整板费用，计入外围器件、损耗、MOQ、包装倍数、价格阶梯及每种料的一次性费用。损耗和制造费用有正式数据时再计入采购决策，当前计算器按采购件数、目录报价与已知上料费输出小计。缺价、待核验和缺货必须能追溯到料号，保留备选理由与更新日期。

## 一、产品定位

用户在 Codex、Claude Code 等 AI 助手中直接提出需求。

> 帮我设计一块基于 ESP32-C3 的温湿度采集板，USB-C 供电，支持 Wi-Fi，尺寸控制在 40 × 30 mm，使用嘉立创专业版绘制，优先选择嘉立创基础库器件，后续需要设计外壳和固件。

| 阶段 | AI 执行的工作 | 主要产物 |
|---|---|---|
| 需求分析 | 补充必要参数，分析可行性 | 产品规格书 |
| 方案设计 | 确定系统架构、电源树、接口和器件方案 | 设计方案 |
| 器件选型 | 查询库存和价格，核对原厂手册与封装 | BOM、器件资料 |
| 原理图设计 | 操作 EDA 放置器件、连接网络、整理图面 | 原生原理图 |
| 电路仿真 | 验证关键支路和工作边界 | 仿真结果 |
| PCB 设计 | 绘制板框，完成布局、布线、铺铜和丝印 | 原生 PCB |
| 自动审查 | 执行 ERC、DRC、网络一致性检查和视觉检查 | 审查结果及修正记录 |
| 跨端开发 | 开发固件、参数化外壳和配套软件 | 可运行工程 |
| 生产交付 | 导出制造资料，核对版本和装配信息 | 生产文件 |

完成初版后，用户可以继续提出局部改版要求。

> 把 USB 接口向右移动 3 mm，重新调整附近的器件和走线，同步修改外壳。

AI 读取现有工程，确认接口位置和受影响的网络，更新机械契约，调整 PCB 与外壳开口，再通过设计差异、原生检查和图面复核验证改动范围。

## 二、整体架构

Fabloom-Plus 采用本地模块化架构。Skills 指导专业工作，MCP 和原生 API 执行工具操作，规则引擎检查工程约束。

```text
                    用户自然语言需求
                           │
              Codex / Claude Code / Cursor
                           │
                     Fabloom-Plus
                           │
         ┌─────────────────┼─────────────────┐
         │                 │                 │
       Skills          MCP / API      Engineering Rules
      专业工作流         工具执行           工程规则
         │                 │                 │
         └─────────────────┼─────────────────┘
                           │
                    Project Context
                 产品规格、设计决策、契约
                           │
      ┌─────────────┬──────┴──────┬─────────────┐
      │             │             │             │
     EDA         固件开发       机械设计       配套软件
      │             │             │             │
      └─────────────┴──────┬──────┴─────────────┘
                           │
                  验证、修正、经验沉淀
```

| 核心模块 | 职责 |
|---|---|
| **Agent** | 理解用户需求，进行工程推理，制定方案并处理异常 |
| **Skills** | 指导 AI 执行专业任务、选择工具和判断结果 |
| **MCP / API** | 操作 EDA、查询器件、读取设计数据 |
| **Rules** | 检查可以确定性判断的工程约束 |
| **Knowledge** | 保存经过验证的设计经验、参考电路和专业知识 |
| **Context** | 保存项目需求、设计意图、当前进度和未解决问题 |
| **CLI** | 为 AI 和工程师提供稳定、可重复执行的工程操作 |

现有 AI 客户端负责模型调用、对话和会话上下文管理。Fabloom-Plus 负责硬件工程领域的工作流、工具集成、项目状态和验证能力。

## 三、推荐技术栈

核心代码采用 Python，嘉立创专业版等原生接口按需使用 TypeScript。Skills 使用 Markdown，结构化数据使用 JSON，程序标识和键名使用英文，描述、诊断与代码注释使用简体中文。

| 技术领域 | 推荐技术 | 选型理由 |
|---|---|---|
| 核心开发语言 | Python 3.12+ | EDA、工程计算、仿真、CAD 生态丰富 |
| 包管理 | uv + Hatchling | 环境隔离、依赖锁定、构建与分发 |
| CLI | Typer + Rich | 组织子命令，方便工程师和 AI 调用 |
| 数据模型 | Pydantic v2 | 强类型校验，自动生成 JSON Schema |
| AI Skills | `SKILL.md` + Markdown | 便于阅读、维护和按需加载 |
| 项目级约束 | `AGENTS.md` | 在工程上下文中声明通用约束 |
| MCP 开发 | 官方 Python MCP SDK | 提供 Fabloom 专属工具，支持 stdio |
| KiCad | KiCad MCP + IPC API + `kicad-cli` | 编辑工程、读取状态、执行原生检查 |
| 嘉立创专业版 | `easyeda-agent` + 官方 `eda` API + TypeScript | 操作编辑器和原生设计对象 |
| 器件供应链 | JLCPCB MCP、LCSC、Digi-Key | 选型、库存、价格及资料查询 |
| 工程计算 | Decimal + NumPy + SciPy | 精确尺寸计算及电路分析，科学计算依赖按需安装 |
| 几何处理 | Shapely | 板框、净距、碰撞和区域分析 |
| 视觉审查 | Pillow + SVG 渲染 + AI 多模态 | 图面检查、局部放大和问题定位 |
| 电路仿真 | Ngspice | 电源、模拟电路和瞬态分析 |
| 机械设计 | CadQuery / OpenSCAD | 参数化建模与 STEP、STL 输出 |
| 数据存储 | JSON + Markdown + SQLite | 工程文件可追踪，本地缓存可重建 |
| 质量保证 | pytest + Ruff + mypy | 自动测试、统一格式及类型检查 |
| 持续集成 | GitHub Actions | 跨平台构建、测试和发布 |

Windows 上通过 npm 或 Python 安装工作台。客户端登记表统一维护技能目录、项目配置和 stdio 启动格式。安装器按路径复用技能与服务，以文件及服务摘要识别用户修改。升级前核对变更，写入失败时逆序恢复。KiCad 10 和嘉立创专业版共享工程规则，各自保留原生操作能力。

前期工具调查发现 KiCad MCP 提供工程创建、元件放置、PCB 同步、布线、铺铜和 ERC/DRC 等工具。首版需要实测原理图接线、保存、重新打开和网表回读，逐项记录工具版本与实际支持的操作。

## 四、项目目录设计

Fabloom-Plus 使用独立的项目根目录 `Fabloom-Plus/`。以下为目标结构，首版按实际实现和调用需求创建模块。

```text
Fabloom-Plus/
├── AGENTS.md                    项目通用约束
├── README.md                    安装与自然语言使用示例
├── pyproject.toml               Python 工程配置
├── uv.lock                      依赖锁文件
│
├── skills/                      AI 专业技能
│   ├── fabloom-design/          产品设计主入口
│   ├── fabloom-sourcing/        器件选型与手册核验
│   ├── fabloom-datasheet/       原厂 PDF 检索与参数追溯
│   ├── fabloom-pinmux/          物理引脚、复用与启动
│   ├── fabloom-electrical/      电气预算和器件裕量
│   ├── fabloom-emc/             回流、隔离与保护
│   ├── fabloom-schematic/       原理图设计
│   ├── fabloom-pcb/             PCB 布局布线
│   ├── fabloom-simulation/      电路仿真
│   ├── fabloom-review/          工程审查
│   ├── fabloom-firmware/        嵌入式固件
│   ├── fabloom-enclosure/       外壳结构
│   └── fabloom-companion/       配套软件
│
├── src/fabloom/                 确定性工程能力
│   ├── cli.py                   命令入口
│   ├── project/                 工程管理与上下文
│   ├── contracts/               跨端契约
│   ├── rules/                   可执行工程规则
│   ├── adapters/                外部工具适配
│   │   ├── kicad/
│   │   ├── easyeda/
│   │   ├── sourcing/
│   │   └── spice/
│   ├── analysis/                几何、电气和视觉分析
│   ├── generators/              跨端代码生成
│   └── mcp/                     Fabloom MCP 服务
│
├── knowledge/                   工程知识库
│   ├── circuits/                经过验证的参考电路
│   ├── components/              器件族设计注意事项
│   ├── layout/                  布局布线经验
│   ├── manufacturing/           可制造性约束
│   └── lessons/                 通用问题与经验
│
├── templates/                   产品工程模板
├── integrations/                AI 客户端接入配置
├── examples/                    完整参考产品
├── tests/                       自动化测试
└── docs/                        架构、开发与使用文档
```

## 五、Skills 设计

一个主 Skill 负责识别任务和选择专业 Skill。专业 Skill 说明适用条件、工具调用方法、完成标准和异常处理。原版的原理图、PCB 设计和视觉审查流程可作为整理专业知识的依据。[原版设计流程](../Fabloom/skills/hw-product-flow/SKILL.md)

以 PCB 设计技能为例，入口文件保留通用流程，专项资料按当前任务加载。

```text
fabloom-pcb/
├── SKILL.md                     触发条件、工作流程和完成条件
├── references/
│   ├── placement.md             布局方法
│   ├── routing.md               布线方法
│   ├── power.md                 电源与回流路径
│   ├── crystal.md               晶振布局
│   ├── silkscreen.md            丝印规范
│   └── visual-review.md         视觉检查方法
└── scripts/                     该技能专用的辅助脚本
```

用户只要求修改 PCB 丝印时，主 Skill 加载 PCB 丝印和视觉检查相关资料。用户从零设计完整产品时，按设计进度逐步加载选型、原理图、仿真、布局布线和跨端开发等专业技能。

已有的 `kicad-happy`、`easyeda-agent`、`pcb-layout-design`、`datasheets`、`emc`、`spice` 等外部技能通过集成配置接入。配置中记录适用范围和经过验证的版本，减少重复维护。

## 六、MCP 工具设计

优先复用现有专业 MCP 和原生工具，使用轻量的 `fabloom-mcp` 补充跨工具、跨工程的能力。

| 工具 | 职责 |
|---|---|
| `kicad` | 原理图和 PCB 原生编辑 |
| `jlcpcb` | 器件查询、库存、封装与价格 |
| `easyeda-agent` | 通过 CLI 和原生 API 操作嘉立创专业版 |
| `fabloom` | 工程上下文、设计检查、数据关联和结果反馈 |

Fabloom 自有 MCP 优先实现以下八个工具。

| 工具名称 | 功能 |
|---|---|
| `get_project_context` | 获取当前产品规格、设计决策和待解决事项 |
| `get_design_rules` | 按器件、网络类型和设计阶段查询适用规则 |
| `validate_contracts` | 校验跨端接口契约 |
| `inspect_design` | 读取原生设计数据并生成结构化摘要 |
| `check_connectivity` | 核查原理图网络与 PCB 焊盘映射 |
| `check_layout` | 检查净距、重叠、特殊网络和布局约束 |
| `render_design` | 导出原理图、PCB 以及指定问题区域的图像 |
| `compare_design` | 比较修改前后的工程差异 |

CLI 和 MCP 共用同一套 Python 业务代码。专业 EDA 已提供的底层操作直接使用对应工具。

## 七、如何真正约束 AI

AI 每次修改设计都要从原生工程读回结果，定位问题并验证修正。四种约束机制分别承担不同职责。

| 机制 | 适用内容 |
|---|---|
| `AGENTS.md` | 全局行为规范、工程边界、同一 EDA 文档的单写入者约束 |
| Skills | 设计方法、操作顺序、专业判断和异常处理 |
| Python 规则 | 引脚冲突、几何净距、网络一致性、机械尺寸 |
| 原生工具与视觉审查 | ERC、DRC、仿真、真实图面和人工复核 |

### 规则示例

晶振布局规则采用英文键名和中文描述。`scope` 限定适用的网络，`max_via_count` 提供可直接执行的判断条件，`remediation` 给出修正方法。

```json
{
  "rule_id": "PCB_CRYSTAL_NO_VIA",
  "category": "signal_integrity",
  "severity": "error",
  "description": "外部晶振时钟网络禁止通过过孔换层。",
  "scope": "crystal_clock",
  "max_via_count": 0,
  "remediation": "调整晶振和负载电容位置，采用同层短路径连接。"
}
```

每条规则需要明确适用条件、依据和检查能力。规则无法取得必要数据时返回 `missing`，需要专业判断时返回 `manual_review`。必须在写入前强制执行的约束由受控写入接口检查，避免仅依靠 Skill 提示。

### 修改与复核流程

```text
读取设计现状 → 确定修改范围 → 保存修改前快照
      ↓
执行 EDA 操作 → 保存 → 重载 → 读取实际设计数据
      ↓
原生检查 → 工程规则检查 → 导图视觉检查
      ↓
发现问题 → 定位根因 → 修改 → 重新验证
      ↓
记录有效结果和剩余问题
```

同一根因连续两轮修正后仍然存在时，暂停重复修改，保留现场并向用户说明原因。

## 八、产品工程结构

工作台和用户创建的硬件产品工程独立管理。以下示例展示完整产品的目录结构，纯 PCB 项目按实际需求启用相关模块。

```text
My-Sensor/
├── AGENTS.md                  当前产品的 AI 工作规范
├── product.json               产品标识、模块、版本和 EDA 类型
├── spec.md                    产品需求与关键设计指标
├── decisions.md               设计决策及其依据
├── contracts/
│   ├── pinmap.json            引脚、电平与外设约束
│   ├── mechanical.json        板框、安装孔与开口
│   └── protocol.md            通信协议
├── hardware/                  原生 EDA 工程
├── datasheets/                原厂手册
├── simulation/                仿真模型与结果
├── firmware/                  嵌入式固件
├── enclosure/                 参数化外壳
├── software/                  配套软件
├── audit/                     审查记录和经验
└── production/                制造交付文件
```

规格和契约表达设计意图，原生 EDA 工程记录实际电路连接与几何状态。新会话开始时，AI 读取规格、契约、决策记录和原生设计，识别用户在编辑器中手动完成的修改，再确定本次操作范围。

## 九、如何利用原有两个项目

Fabloom-Plus 使用独立的工程格式和发布周期。原有能力经过实际用例验证后逐项引入，控制首版复杂度。

### 从 Fabloom 提取

- AI 研发工作流和专业 Skills。
- MCP 配置、工具发现和安装经验。
- PCB 工程规范、视觉审查和五大专项审查。
- 软硬件协同设计方法。

### 从 Fabloom-Next 提取

- Pydantic 数据模型和统一中文诊断。
- KiCad、嘉立创原生数据采集能力。
- 几何计算、机械约束与跨端代码生成。
- 经过测试的文件事务处理、制造文件核验和测试样例。

[原版项目](../Fabloom/README.md) · [Next 架构](../Fabloom-Next/docs/architecture.md)

## 十、开发路线

| 版本 | 开发重点 | 验收标准 |
|---|---|---|
| **0.1.0** | AI 接入、Skill 自动发现、EDA 能力实测 | AI 能创建原生工程、放置和连接元件、保存并回读网表 |
| **0.2.0** | 需求分析、选型、原理图设计 | 从自然语言生成可编辑原理图，完成手册核验、ERC 和视觉检查 |
| **0.3.0** | PCB 布局布线、铺铜与丝印 | AI 完成一块两层板，原生 DRC、网络一致性和视觉检查通过 |
| **0.4.0** | 自动修正与增量改版 | 根据第二次自然语言指令局部改板并验证影响范围 |
| **0.5.0** | 嘉立创专业版完整接入 | 同一参考产品在第二种 EDA 中完成设计和验证 |
| **0.6.0** | 工程规则、仿真与经验沉淀 | 能发现预先植入的典型设计错误并指导修正 |
| **0.7.0** | 固件、外壳、上位机协同 | 完成一个跨端参考产品 |
| **0.8.0** | 双层与四层板通用流程、嘉立创深度接入 | 跨产品复现原生布局、内层制造和专业版过孔写入回读 |
| **0.9.0** | 走线避障、自动仿真和组合选型 | 识别异网冲突，核对网表驱动的 RC 响应，比较互斥组合与多供应商成本 |
| **1.0.0** | 工作台软件正式发布 | 测试通过，验证安装、Agent 配置和 MCP 握手，交付发行包 |
| **1.1.0** | 手册约束驱动设计 | 核对原厂引文和原生引脚，复算工况裕量，检查实填铜区，按公差组合仿真，保留样板验证项 |
| **1.2.0** | 手册提取、约束选型、模块复用和装配复核 | 提取真实手册的待核参数和物理脚，排除越界候选，展开单页模块，从指定位置筛选布局并导出版本绑定的离线报告 |
| 样板到位后 | Climate C3 实物验收 | 实际打板、装配、点亮，按九项判据记录实测、问题和复测结果 |

## 十一、首个参考项目

首块验证板选择 **USB-C 供电的环境传感器开发板**，包含电源转换、微控制器、I²C 传感器、状态指示灯、按键和调试接口。具体器件在设计阶段根据原厂资料和库存确定。

该项目覆盖器件选型、电源、数字接口、布局布线、固件、外壳及上位机。按开发路线逐步验证三个问题。

1. **从需求到图纸。** AI 能否从一句自然语言需求开始，绘制出可继续编辑的原理图和 PCB？
2. **发现并修正问题。** AI 能否通过原生检查、工程规则和视觉反馈，发现并修正自己的设计错误？
3. **基于已有工程改版。** AI 能否理解原有设计，按用户要求准确完成局部修改并验证影响范围？
