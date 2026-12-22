# Fabloom-Plus 架构与目录

Fabloom-Plus 是本地硬件研发工作台。AI 客户端负责理解需求和安排操作，技能说明工程步骤，Python CLI 读写文件、运行官方工具并输出可复核的证据。[使用手册](guide.md) · [功能核查](design-audit.md)

## 工作台目录

```text
Fabloom-Plus/
├── AGENTS.md                    项目通用约束
├── README.md                    安装与自然语言使用示例
├── pyproject.toml               Python 工程配置
├── uv.lock                      依赖锁文件
│
├── skills/                      AI 专业技能
│   ├── fabloom-design/          产品设计主入口
│   ├── fabloom-brainstorm/      需求澄清与方案评估
│   ├── fabloom-continue/        任务交接与改版影响
│   ├── fabloom-sourcing/        器件选型与手册核验
│   ├── fabloom-datasheet/       原厂 PDF 检索与参数追溯
│   ├── fabloom-electrical/      引脚分配、启动状态与电气预算
│   ├── fabloom-schematic/       原理图设计
│   ├── fabloom-pcb/             PCB 布局布线、回流与 EMC
│   ├── fabloom-simulation/      电路仿真
│   ├── fabloom-review/          工程审查
│   ├── fabloom-firmware/        嵌入式固件
│   ├── fabloom-enclosure/       外壳结构
│   └── fabloom-companion/       配套软件
│
├── src/fabloom/                 确定性工程能力
│   ├── cli.py                   统一命令入口、参数和退出码
│   ├── core/                    基础类型、单位、错误、文件操作和写入锁
│   ├── workspace/               客户端发现、环境诊断与技能安装管理
│   ├── project/                 产品范围、任务、上下文、快照和版本指纹
│   ├── models/                  原理图、PCB、工程契约与验收数据模型
│   ├── adapters/                原生 EDA 工具适配
│   │   ├── backend.py           按产品选择后端，统一回读、快照升级、原生检查和导图
│   │   ├── kicad/               KiCad 读写、原生检查和 PCB 工作进程
│   │   └── easyeda/             嘉立创网表、归档、几何和图页回读
│   ├── design/                  方案、模块组合、原理图计划和 PCB 改版
│   ├── engineering/             电气计算、布线、EMC 与 Ngspice 仿真
│   ├── rules/                   规则目录、工程约束执行和机械检查
│   ├── sourcing/                手册、选型、采购和批量成本
│   ├── verification/            ERC、DRC、连通性、布局和视觉复核
│   ├── manufacturing/           Gerber、钻孔、BOM、CPL、钢网和制造复验
│   ├── acceptance/              工程验收、样板实测和复测归档
│   └── reporting/               离线报告、图面展示和装配定位
│
├── .agents/skills/              由 skills/ 同步的工作区发现目录
├── knowledge/lessons/           工程经验与复核依据
├── packages/cli/                npm 命令行入口
├── tests/                       自动化测试
└── docs/                        架构、开发与使用文档
```

技能的维护入口是 `skills/`，工作区发现目录和发行包从这里获取同一套入口及参考资料。使用 `fabloom skills list` 查询可用技能，使用 `fabloom --help` 查询当前命令。安装工具、查询状态和核心诊断仅加载工作区依赖。主帮助和工程操作按需构建完整命令树。[命令入口](../src/fabloom/cli.py) · [资源定位](../src/fabloom/workspace/resources.py)

任务阶段与技能入口分别管理。`context --stage pinmux` 由电气技能引导核对物理引脚，`context --stage emc` 由 PCB 技能引导核对回流和干扰。已有任务可以沿用这两个阶段执行 `stage-check`。[阶段配置](../src/fabloom/design/stages.py) · [引脚分配](../skills/fabloom-electrical/references/pinmux.md) · [回流与保护](../skills/fabloom-pcb/references/emc.md)

本机可在仓库根下使用 `products/` 存放产品，`output/` 保存交付物，`.work/` 暂存试验数据。这些路径由 Git 和 Ruff 忽略。源码包与 wheel 按构建配置收录工作台代码、报告模板、技能和知识文件。自动化测试在临时目录独立构造工程。[构建配置](../pyproject.toml) · [测试数据](../tests/conftest.py)

## 依赖与数据流

- `core` 提供基础类型、单位、状态、摘要与文件事务。`models` 定义统一网表、板图、工程契约和验收数据。两种编辑器分别实现原生解析、旧快照补读、检查和导图。工程层通过公共后端调用这些能力。[后端选择](../src/fabloom/adapters/backend.py) · [版本比较](../src/fabloom/project/history.py)
- `engineering` 负责工况计算与仿真。`rules` 以可执行规则核对约束。`sourcing` 复用电气标称值解析，模块发布与批量计价共用订货身份核验。国内自购与贴片渠道各自校验分仓、阶梯价和库存。[标称值](../src/fabloom/engineering/values.py) · [物料核对](../src/fabloom/sourcing/mapping.py) · [报价渠道](../src/fabloom/sourcing/providers/base.py)
- `design` 编排方案、任务、模块和改版。`verification` 对同一份原生回读执行契约、连通性和布局核验。候选改版在比较前再次核对文件指纹，提交前还会检查源工程和候选是否发生变化。[改版流程](../src/fabloom/design/board.py) · [复核入口](../src/fabloom/verification/review.py)
- `manufacturing` 生成和复验制造包，`acceptance` 绑定工程版本、实测记录与复测附件。`reporting` 汇集证据并生成离线报告。[制造复验](../src/fabloom/manufacturing/verification.py) · [工程验收](../src/fabloom/acceptance/assessment.py) · [报告](../src/fabloom/reporting/report.py)

架构测试核对 13 个包的直接依赖和循环引用，检查两种原生后端的隔离，并从独立进程验证工作区启动。新增业务能力时，同步核对导入方向与实际命令入口。[架构测试](../tests/test_architecture.py)

## 产品设计流程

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

选型先核验允许的输入、负载、精度、温升、启动状态、引脚、封装和可供数量。对通过核验的候选，在同一币种、数量和报价时间下比较整板费用，计入外围器件、损耗、MOQ、包装倍数、价格阶梯及每种料的一次性费用。损耗和制造费用有正式数据时再计入采购决策，当前计算器按采购件数、目录报价与已知上料费输出小计。缺价、待核验和缺货必须能追溯到料号，保留备选理由与更新日期。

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

## 产品工程目录

工作区通过 `fabloom init` 为所选客户端一次安装全部技能。`fabloom init <目录>` 为每个产品独立建立硬件工程。用 `--module` 指定额外交付，或用 `--full` 建立下图所示的全部模块。任务、采购、审查与制造文件在对应操作中写入。

`modules enable/disable` 修改 `product.json` 的长期范围，`--only` 在这个范围内选择本次任务。`continue`、`context`、`impact` 和 `stage-check` 共用阶段判断，保留跨模块依赖与已填写的板级约束。验收、复测和复盘沿用同一产品范围。电路库由独立的 `module` 命令管理。[模块定义](../src/fabloom/models/delivery.py) · [范围管理](../src/fabloom/project/scope.py) · [验收计划](../src/fabloom/models/qualification.py)

```text
<产品目录>/
├── AGENTS.md                  当前产品的 AI 工作规范
├── product.json               产品标识、模块、版本和 EDA 类型
├── spec.md                    产品需求与关键设计指标
├── decisions.md               设计决策及其依据
├── architecture.md           模块划分、电源、信号和机械接口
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
├── sourcing.json              基准采购快照
├── audit/                     审查记录和经验
└── production/                制造交付文件
```

规格和契约表达设计意图，原生 EDA 工程记录实际电路连接与几何状态。新会话开始时，AI 读取规格、契约、决策记录和原生设计，识别用户在编辑器中手动完成的修改，再确定本次操作范围。

## 产品工程验收

以用户提供的规格、原生工程和对应版本的实测记录逐项验证。

1. **从需求到图纸。** AI 能否从一句自然语言需求开始，绘制出可继续编辑的原理图和 PCB？
2. **发现并修正问题。** AI 能否通过原生检查、工程规则和视觉反馈，发现并修正自己的设计错误？
3. **基于已有工程改版。** AI 能否理解原有设计，按用户要求准确完成局部修改并验证影响范围？
