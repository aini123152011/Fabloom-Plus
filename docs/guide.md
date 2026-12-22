# Fabloom-Plus 使用手册

[项目首页](../README.md) · [客户端选择](#多客户端接入) · [产品范围](#产品范围和单次任务) · [改版](#新建与改版) · [CLI 命令](#命令和工具) · [工程约束](#手册与工程约束) · [实物验收](#实物验收与复测)

安装与维护命令在目标工作区执行。下文使用 PowerShell，带 `uv run` 的命令从源码根目录执行。已安装命令行工具时可以直接使用 `fabloom`。

## Windows 快速开始

npm 包 `@zzqbiv05cx/fabloom` 需要 Node.js 18.17+。运行时优先使用 uv，也可以用带 venv 和 pip 的 Python 3.12+。首次启动联网安装按哈希锁定的依赖。以下命令打开 Agent 多选菜单。

```powershell
npx.cmd @zzqbiv05cx/fabloom@latest init
```

经常使用时全局安装 CLI，在每个工作区根目录各执行一次 `init`。下面的命令直接选择 Codex 和 ZCode。

```powershell
npm.cmd install -g @zzqbiv05cx/fabloom@latest
fabloom init --codex --zcode
fabloom status
```

也可以下载 GitHub Release 中的 `.tgz` 到 `dist/` 后从本地文件启动。这里的 `--yes` 属于 npx。

```powershell
npx.cmd --yes --package=./dist/zzqbiv05cx-fabloom-1.2.0.tgz fabloom setup .\my-workspace
```

在目标工作区运行 `fabloom init` 或 `fabloom setup` 打开多选菜单。已检测的客户端排在前面并默认勾选，已有工作区只列出可追加的客户端。用 `↑` `↓` 移动、空格切换、`a` 全选、`n` 清空、回车确认。按 `Esc` 或 `Ctrl+C` 取消。`fabloom init --dry-run` 在确认后仅预览变更。`fabloom init <产品目录>` 创建独立硬件产品。

直接指定 `fabloom init --zcode --cursor`、`fabloom setup -a claude-code,cursor -a qwen-code` 或 `--all` 可以跳过菜单。`fabloom init -y`、`--no-interactive` 和非交互终端沿用自动检测，在未检测到客户端时使用 `universal`。

安装结果的 `skills` 列出全部 13 个技能，`next_steps` 提示如何开始设计。重新打开工作区后可以说“用 Fabloom 在 products/monitor 创建温湿度计，先估算 5 块板子的物料成本”。已有产品可以说“继续 monitor，这次只检查 PCB 和 USB-C 接口”。

## 多客户端接入

默认安装将技能、参考资料和工程经验写入工作区。`fabloom doctor` 直接检查内置技能和 PCB 规则。使用命令行时，可用 `npx @zzqbiv05cx/fabloom@latest` 代替全局的 `fabloom`。

`fabloom agents` 列出每个客户端的技能目录和检测结果。ZCode 用户可执行 `fabloom setup --zcode`，重新打开工作区后使用 `fabloom-design`。

| 客户端标识 | 工作区技能目录 |
|---|---|
| `codex`、`cursor`、`gemini-cli`、`github-copilot`、`copilot-cli`、`opencode`、`kilo`、`antigravity`、`droid`、`cline`、`kimi-code-cli`、`amp`、`zed`、`universal` | `.agents/skills` |
| `claude-code`、`qwen-code`、`kiro-cli` | `.claude/skills`、`.qwen/skills`、`.kiro/skills` |
| `zcode`、`devin`、`roo`、`windsurf` | `.zcode/skills`、`.devin/skills`、`.roo/skills`、`.windsurf/skills` |
| `trae`、`trae-cn` | `.trae/skills` |
| `qoder`、`codebuddy`、`lingma`、`augment`、`continue` | `.qoder/skills`、`.codebuddy/skills`、`.lingma/skills`、`.augment/skills`、`.continue/skills` |

### 官方工具

基础安装和 `fabloom doctor` 只依赖工作台。按工程类型选择用户自行安装的官方工具。

- KiCad 10 随附 `kicad-cli`，请将其加入 PATH，或用 `KICAD_CLI` 指定路径。执行 `fabloom doctor --profile kicad` 核对版本。`revise-board` 使用 KiCad 自带的 `pcbnew`，必要时用 `KICAD_PYTHON` 指定包含该模块的解释器。[KiCad 官方下载](https://www.kicad.org/download/)
- 嘉立创 EDA 专业版负责绘图、修改、原生检查和文件导出。需要官方 CLI 时将 `lceda-pro` 加入 PATH，执行 `fabloom doctor --profile easyeda`。出现 `connected: false` 表示 CLI 已安装，启动专业版后可用 `lceda-pro doctor` 复查。已有归档和网表可以直接在本地核对。[嘉立创 EDA 专业版](https://pro.lceda.cn/)

### 日常维护

在已安装的工作区内运行以下命令。更换 npm 或 Python 发行包后，先预览升级范围。

```powershell
fabloom doctor --profile core
fabloom status
fabloom skills list
fabloom update --dry-run
fabloom update
fabloom repair
fabloom uninstall --agent cursor --dry-run
```

`setup` 可追加客户端。`repair` 按当前版本补齐缺失的技能、工程经验和参考资料。`uninstall` 省略客户端时移除全部受管项，共用目录由最后一个使用者释放。安装、升级、修复、卸载均支持 `--dry-run`。

`.fabloom/manifest.json` 使用第 2 版格式，记录工作台版本、客户端、技能目录、文件归属和摘要。安装前已有且内容相同的文件归用户所有。遇到本地修改时整批停止，核对 `conflicts` 后重试。升级涉及的原技能、工程经验与清单保存在 `.fabloom/backups/`。

npm 运行环境按内容摘要保存在 `%LOCALAPPDATA%\Fabloom\runtimes`，可通过 `FABLOOM_DATA_DIR` 指定数据根目录。

### Python 与源码开发

单独安装 `wheel` 时，可在新环境检查工作台。

```powershell
uv venv --python 3.12 .venv-fabloom
uv pip install --python .venv-fabloom/Scripts/python.exe dist/fabloom_plus-1.2.0-py3-none-any.whl
.\.venv-fabloom\Scripts\fabloom.exe setup .\my-workspace --claude --cursor
.\.venv-fabloom\Scripts\fabloom.exe doctor
```

从源码运行需要 Python 3.12+ 和 uv，首次运行前执行 `uv sync --locked`。

## 产品范围和单次任务

`fabloom init` 在工作区配置客户端。`fabloom init <产品目录>` 在新的或空的目录创建产品，默认只启用 `hardware`。同一个工作区可以放多个交付范围不同的产品。下列命令使用当前仓库源码，npm 的 `@latest` 对应已发布版本。

```powershell
uv run fabloom init products/sensor
uv run fabloom modules list products/sensor
uv run fabloom modules enable products/sensor firmware enclosure companion --dry-run
uv run fabloom modules enable products/sensor firmware enclosure companion
uv run fabloom modules disable products/sensor firmware enclosure companion
```

`product.json` 中的 `modules` 记录长期交付范围。启用时补齐目录和缺失的契约，已有契约沿用原文。停用时保留文件、任务、依赖、验收计划和历史实测记录，重新启用可续做。已完成的前置任务仍按证据核对，未完成的依赖会显示在 `waiting_for` 中。启停均支持 `--dry-run`。

| 模块 | 用途 | 启用时补齐的契约 |
| --- | --- | --- |
| `hardware` | 必选，含方案、选型、电气、原理图、PCB、制造和审查 | 按设计需要填写 |
| `simulation` | Ngspice 仿真 | 在 `qualification.json` 的 `circuits` 登记电路 |
| `firmware` | 嵌入式固件 | `contracts/pinmap.json` |
| `enclosure` | 参数化外壳 | `contracts/mechanical.json` |
| `software` | 上位机，命令行也接受 `companion` | `contracts/protocol.md` |

新产品可以直接运行 `uv run fabloom init products/controller --module firmware --module simulation`。`--full` 一次启用全部模块。`modules` 管理产品交付范围，单数 `module` 管理可复用电路库。

如果只想暂停本轮的固件、外壳和上位机开发，在相关命令中传入 `--only hardware`。需要同时仿真时用 `--only hardware,simulation`，选取的模块须已在产品中启用。`--only` 只对当前命令有效，`--scope` 用于任务的位号或接口标签。

```powershell
uv run fabloom continue products/sensor --only hardware
uv run fabloom context products/sensor --stage pcb --only hardware
uv run fabloom stage-check products/sensor --stage pcb --only hardware
```

在产品目录可以直接运行 `fabloom continue`。按返回的 `context_command` 读取任务资料，按 `active_modules` 和 `skills` 进入当前阶段。`impact.reviews` 中的复查命令沿用本次范围，`impact.deferred` 列出长期启用、本轮暂缓的复查。更新交接基线前把暂缓项记入任务。只做硬件时仍核对已填写的引脚表、板框、开孔与天线净空。范围缩小时用具体阶段自检，`assess` 始终按产品长期范围验收。

## 方案探索与任务交接

产品方向未定时，可以让 `fabloom-design` 按场景调用 `fabloom-brainstorm`。它先查已有工程资料，每轮只追问一个影响方向的问题。已明确的小改动可以直接进入专业设计步骤。

```powershell
uv run fabloom init products/monitor --eda easyeda
uv run fabloom brainstorm products/monitor idea "桌面环境监测器" --question "首版需要联网吗？"
```

在 `tasks/idea/requirements.md` 记录场景和范围，按[方案输入示例](../skills/fabloom-brainstorm/references/proposal.md) 填写 `tasks/idea/proposal.json`。以单板实装物料上限 35 元为例，在 `contracts/cost.json` 写入 `{"currency":"CNY","bom_per_board":"35"}`。运行 `uv run fabloom feasibility products/monitor idea` 比较必需功能、电压、电流、功耗、板框和采购预算。候选清单就绪后加 `--online` 查询嘉立创国内报价。手工估值会列出待询项，缺资料返回退出码 2，硬冲突返回 1。

核对各路线的 `issues`、`missing` 和 `risks`。推荐顺序优先考虑无硬冲突且依据完整的路线，同等条件按输入顺序。把选定的路线与依据填入 `selected` 和 `reason` 后复算。把确定的规格、模块边界与选择依据分别写入 `spec.md`、`architecture.md` 和 `decisions.md`。复杂任务可在任务目录内按需补充 `design.md`、`plan.md` 和 `research/`。

```powershell
uv run fabloom task update products/monitor idea --status done --note "首版范围已确定" --evidence tasks/idea/proposal.json
uv run fabloom task create products/monitor power "核对电源" --depends-on idea --stage electrical --scope USB
uv run fabloom task update products/monitor power --status in_progress --next-step "核对显示屏启动电流"
uv run fabloom task list products/monitor
uv run fabloom continue products/monitor
```

任务编号使用小写英文、数字、连字符或下划线，以字母或数字开头。状态可选 `todo`、`in_progress`、`blocked`、`done`。重复 `--scope`、`--depends-on` 或 `--evidence` 可列出多项，更新时替换相应整组。证据路径相对于产品根目录，文件变化会使依赖它的后续任务等待复核。每次 `task update` 都会重设该任务的交接基线，请先核实磁盘变化。

`continue` 优先恢复可执行的进行中任务。用 `--task power` 指定任务，`--check` 通过对应的 EDA 后端复核 ERC、DRC。查看 `changes` 的增删改、`stale_evidence` 和 `trials` 中的记录版本。旧工程的 `product.json.pending` 可直接读取，日常进度独立存在 `tasks/<编号>/task.json`。实测结论由 `assess` 核对。

## 任务上下文、变更影响和阶段自检

用已有任务编号读取本轮资料。只想检查某个阶段时可单用 `--stage`，和 `--task` 同用时以显式阶段为准。`context` 省略两项时读取完整工程上下文。

```powershell
uv run fabloom context products/monitor --task power
uv run fabloom context products/monitor --stage pcb
uv run fabloom impact products/monitor --task power
uv run fabloom stage-check products/monitor --task power
uv run fabloom stage-check products/monitor --stage sourcing --quantity 10
```

`context` 按阶段选择契约、技能和规则，`dependencies` 包含前置任务的证据状态。用 `excerpts` 浏览任务正文，单文件最多读取 6000 字符，合计最多 16000 字符。完整资料路径列在 `documents`。`changes` 只比较所选输入、原生文件和当前任务资料。核对全部交接变化时运行 `continue` 或 `impact`。

改版前执行 `uv run fabloom snapshot products/monitor`，保存返回的编号。修改并重载原生文件后，在 `task update` 前运行以下命令，把占位符替换成快照编号。

```powershell
uv run fabloom impact products/monitor --task power --snapshot <快照编号>
uv run fabloom continue products/monitor --task power --snapshot <快照编号> --check
```

单独使用 `impact --snapshot` 时只比对原生设计。只提供任务时按交接文件路径推断复查范围，两项都省略时沿用 `continue` 选择的交接基线。`links` 关联前后版本的网络、引脚、位号和当前工程的契约、采购编码。`reviews` 按阶段提供依据、待查文件和命令参数。单独更新报价时复核采购与已有制造包。详细前后值可用 `compare` 查看。

| 阶段 | 自检范围 |
|---|---|
| `brainstorm` | 指定探索任务后复算方案、余量和预算 |
| `design`、`contracts`、`pinmux` | 已启用的跨端契约或指定的引脚分配 |
| `electrical`、`emc` | 手册证据和对应的电气或实布约束 |
| `schematic`、`pcb`、`review` | 原理图、板级或综合复核，校验对应整图版本，四层板含两个内层 |
| `sourcing` | 用工程报价与实际网表核算指定批量，默认 5 块。需新报价时先用 `refresh-prices --online` 查询嘉立创国内接口并核实快照 |
| `simulation` | 逐项运行验收计划中登记的仿真电路 |
| `firmware`、`enclosure`、`software` | 对应契约和验收计划中登记的模块交付件，内容由人工复核 |
| `manufacturing`、`acceptance` | 复验 `production` 制造包或执行整机验收 |

查看 `checks` 的逐项判据和 `next_steps` 的处理建议。`fail` 退出码为 1，`missing`、`error` 为 2。`pass` 与 `manual_review` 均返回 0，后者仍需逐项人工复核。自检只读，交接进度通过 `task update` 记录，样板签认通过 `record-trial` 完成。

## 工程复盘和跨项目复用

在修正前运行 `stage-check`，选择 `lesson_candidates` 中的失败子项。采集命令会重新运行检查，在工程的 `audit/lessons/` 保存来源、适用范围、设计指纹、原始结果和判据。相同证据重复采集会返回原编号。阶段自检、上下文和交接只读取资料。

以 10 块板的采购超支为例。以下 PowerShell 命令从输出取得复盘编号，请按实际故障填写根因、修正和后续建议。

```powershell
uv run fabloom stage-check products/monitor --stage sourcing --quantity 10
$lesson = uv run fabloom lesson capture products/monitor --stage sourcing --check cost --quantity 10 --scope power | ConvertFrom-Json
# 实施修正，核实原生网表和工程内的报价快照后再复验
uv run fabloom lesson verify products/monitor $lesson.id --cause "扩展料上料费超出小批量预算" --fix "换用已核对的基础库料并更新报价"
uv run fabloom lesson promote products/monitor $lesson.id --workspace . --advice "小批量选电源器件时，将扩展料上料费计入整批支出再比价"
uv run fabloom rules --project products/monitor --stage sourcing --scope power
```

成本复验沿用原批量、预算、装配方式、备料比例、模块分配和实装位号。报价来自工程的 `sourcing.json`，需要更新时优先用 `refresh-prices --online` 获取嘉立创国内报价。其他来源可按以下方式采集。

| 来源 | `fabloom lesson capture <工程>` 的选项 | 复验依据 |
| --- | --- | --- |
| 原生检查 | `--stage pcb --check layout.drc` 或 `--stage schematic --check erc` | 原生设计修正后按原规则重新核验，专业版需重导报告 |
| 走线、机械、连通性等 | `--task <任务> --check <失败子项>` | 同一阶段的子检查，任务有多个范围时用 `--scope` 指定一个 |
| 器件替换 | `--snapshot <换料前快照> --ref U1 --quantity 10` | 用 `impact --snapshot` 的 `links.replacements` 定位换料，核对新旧型号、当前采购映射和原生连接 |
| 样板实测 | `--trial <失败记录编号>` | 从 `record-trial` 或验收自检的 `failed_trials` 取编号。按原判据检查同批次同一样品的最新复测、签认和原始附件 |

`lesson list <工程> --details` 查看完整记录。`continue` 的 `lessons` 列出待复验 `open`、已复验 `verified` 和证据过期 `stale`。复验只有在原项通过时才保存结论。发布前再次核实该次结果。工作区默认取工程向上最近的安装清单或经验目录，首次共享可用 `--workspace` 指定包含工程的目录。

已发布的建议位于 `.fabloom/learned/`，独立于技能安装清单。其他工程的 `context --task` 和 `context --stage` 在 `rules` 内显示相关建议，`stage-check` 的 `advice` 提示人工复核，`lesson_refs` 提供内置经验，异常记录见 `lesson_warnings`。任务有范围时匹配同名标签和 `all`，单独按阶段查询时列出该阶段全部范围。工程检查器独立判定阶段结果。建议以发布时的复验证据为准，发现适用条件变化时用 `fabloom lesson retire <工作区> <复盘编号>` 撤回，再复核后发布。

## 跨工程复用电路模块

`module publish` 将单页电路片段、对应位号的采购快照、端口、占板尺寸和布局要求保存到最近工作区的 `.fabloom/modules/`。`module list` 按名称、标签、接口和料号检索。`context` 在 `brainstorm`、`design` 和 `schematic` 阶段返回模块摘要。可从空目录运行两工程示例，验证从发布到合并计价的完整流程。[模块定义、端口规则和 PowerShell 示例](../skills/fabloom-schematic/references/modules.md)

```powershell
uv run fabloom module publish products/source products/source/module.json --workspace .
uv run fabloom module list products/monitor --query power --details
uv run fabloom compose products/monitor/tasks/idea/assembly.json --project products/monitor --quantity 5 --online --output output/monitor-v1
uv run fabloom feasibility products/monitor idea --online
```

模块引用采用 `名称@主版本.次版本.修订号`。内容相同的重复发布返回原版本，变更后递增版本号。`native_checked` 表示来源工程通过原生 ERC、器件身份和逐脚网表比对。`--reference` 发布的参考模板状态为 `reference`，需要人工核验。来源原生文件、独立清单或专业版报告变化时标记 `stale`，组合检查报告冲突并停止导出。

把 `"assembly":"tasks/idea/assembly.json"` 写入 `proposal.json` 的候选路线，省略手填需求和估价。`feasibility` 会应用机械与成本契约，按同一批次合并采购量、包装取整、阶梯价格和上料费。外部输入的峰值和平均电流按端口汇总。多路外部供电需分别复核。`--online` 默认使用立创商城，代贴加 `--provider jlc-smt`。离线时按同一料号最新的快照计价，身份、采购条件或同一时点价格冲突需先核实。

`compose --output` 独占创建结果目录，内含 `drawing.json`、`assembly.json` 核算报告、`sourcing.json` 和 `cost.json`。组合计划声明 `easyeda` 时同时生成专业版逐脚清单 `easyeda.json`。在官方编辑器按计划绘图并保存，`draw` 可用原始组合计划复查来源证据和目标原生连接。目标工程仍需执行图面复核、适用的 DRC 和实测验收。

## 新建与改版

用 `uv run fabloom init products/device` 创建硬件工程（嘉立创 EDA 专业版使用 `--eda easyeda`）。填写 `spec.md` 和 `decisions.md`，按启用模块完善 `contracts/`。已有原生文件时可运行 `uv run fabloom draft-contracts products/device` 自动起草 `pinmap.json`、`sourcing.json`、`mechanical.json` 与原理图分区建议。已有产品可从 `continue` 开始。

以下命令假定已经在 `plans/` 中准备绘图计划，且在 `native/` 中保存了同名的 `device.kicad_pro`、`device.kicad_sch` 和 `device.kicad_pcb`。

```powershell
uv run fabloom context products/device
uv run fabloom compose plans/drawing.json
uv run fabloom draw products/device plans/drawing.json --source native --sync-board
uv run fabloom inspect products/device
uv run fabloom erc products/device
uv run fabloom schematic-layout products/device
uv run fabloom render products/device --side schematic --zones
uv run fabloom connectivity products/device
uv run fabloom layout products/device
```

在 KiCad 官方编辑器中按计划绘制原理图，保存并重载。`draw --source <工程目录>` 从该目录复制与产品名相同的 `.kicad_pro` 和 `.kicad_sch`，通过核验后发布到空硬件目录。输入采用单页单单元符号，`parts` 的 `at`、`fields`、`labels` 和 `notes` 坐标以毫米计；`zones` 声明虚线或实线功能分区框（含 `name`、`title`、`subtitle`、`bounds` 与归属 `refs`），`dividers` 声明模块分隔线，系统在启动编辑器前即校验分区不重叠和器件落框。`wires` 使用 `位号.引脚` 和中间折点，连接点需显式分段。`nets` 列出独立预期，局部网带 `/` 前缀，电源符号从实体引脚表中排除。输入冲突、原生 ERC 错误或回读偏差会中止发布。需要一并导入 PCB 时，先在 KiCad 中从原理图更新 PCB 并保存，再加 `--sync-board` 核验同名 `.kicad_pcb` 的焊盘网络。布局布线和原生 DRC 另行复核。

`compose` 可展开 `blocks` 和 `instances`。每个实例指定 `block`、毫米平移量 `offset`、完整位号映射 `refs` 和网络映射 `nets`，并可设置 `frame: true` 或 `title` 自动按实例外接范围和 `padding_mm` 生成包裹虚线分区框。局部网络可重命名，全局网络在各实例间共享。

改版前运行 `uv run fabloom snapshot products/device` 保存快照。KiCad 的 `draw` 核验成功后返回 `operation=publish_hardware`。准备板图计划后用 `uv run fabloom revise-board products/device plans/board.json products/candidate` 生成独立候选，返回 `operation=create_candidate`。发布前复查输入和已核验的文件，输入变化时需重新运行。在原工程内修改时，用 `uv run fabloom compare products/device <快照编号>` 复核变化。

位置与走线控制点按板框中心线左上角计，向右、向下为正，单位毫米。`relative_to` 支持已定位的父器件。`angle` 是逆时针角度。`traces.nodes` 可混用焊盘名与坐标。局部移动会重接以顶面焊盘中心为端点的直线。未通过检查且有可选择的折点时，从快照恢复后尝试另一种引出方向。`expected_sha256` 可绑定源板版本。输出目录的 `audit/revision` 含计划、检查、差异和原生导图。失败时查看源工程 `audit/failed-*`。目视复核后再选用候选板。[坐标与分支诊断](../knowledge/lessons/board-origin-and-branches.md)

四层板在计划和机械契约的 `inner_planes` 中按层序指定两个内层网络。`clearance_mm` 用于筛选避开异网铜的折点。重铺铜并保存后，逐层复核净距和回流。

## 命令和工具

| CLI 子命令 | 读取内容或检查范围 |
|---|---|
| `context` | 完整工程，或按 `--task`、`--stage` 加载所选契约、规则、技能和上游证据 |
| `modules list/enable/disable` | 查看产品交付范围，启用或停用模块，写入前可用 `--dry-run` 预览 |
| `impact`、`stage-check` | 追溯交接和原生快照差异，按受影响阶段执行自检 |
| `brainstorm`、`feasibility` | 从已有工程创建需求探索任务，比较路线的功能、工程余量和采购预算 |
| `task create/update/list`、`continue` | 管理任务、依赖和证据，核对交接后变更和原生检查 |
| `rules` | 用 `--project` 定位工作区，按 `--stage`、`--component`、`--scope` 筛选规则 |
| `lesson capture/list/verify/promote/retire` | 采集工程证据，复验实际修正，发布和撤回人工建议 |
| `fetch-datasheet` | 将指定的原厂 HTTPS 直链下载到工程手册目录，返回摘要与页数 |
| `datasheet` | 在本地 PDF 中按关键词、文件名和物理页检索引文与数值片段 |
| `extract-datasheet` | 按指定页提取有表头的参数行、物理脚与 GPIO 待核草案 |
| `module publish/list` | 在工作区发布版本固定的电路，检索端口、参考报价与原生核验依据 |
| `compose` | 展开单页模块实例，校验接口并导出绘图计划、清单和预算结果 |
| `constraints` | 核对型号、摘要、引文及引脚、电气和实布约束 |
| `validate` | 引脚唯一性、同网电平、原理图映射、板框尺寸、孔位与孔径、孔间重叠、协议正文 |
| `inspect` | 原生网表、板框、圆形钻孔、封装、位置、焊盘、走线、过孔和铜区 |
| `schematic-layout` | 逐页检查原理图标题栏与版本一致性、虚线分区框、分隔线、框重叠、器件落框、分页密度、标签拥挤与电源朝向 |
| `draft-contracts` | 从原生工程反推 `pinmap`、`sourcing`、`mechanical` 草案及原理图推荐分区方案 |
| `connectivity` | 逐项比较网表节点与焊盘网络，实际铜连接由 DRC 检查 |
| `layout` | 重新铺铜后执行原生 DRC、原理图一致性、转角、线宽、去耦距离与晶振过孔检查 |
| `revise-board` | 在 KiCad 双层或四层独立候选上布局、改版、重接、回读、对比和导图 |
| `render` | `--side` 选择图面，KiCad 支持 `--zones` 按原理图分区裁图或重复四次 `--region` 传入左、上、宽、高（毫米）。手工整图用 `--confirm-export` 登记 |
| `compare` | 按快照标识读取文件变化及结构化前后值 |
| `price` | 查询立创编号对应的国内库存、封装、原价及折扣阶梯 |
| `refresh-prices` | 从嘉立创开放平台或本地报价生成独立采购快照 |
| `pcb-price` | 按指定的工艺和板数查询国内制板费用 |
| `cost` | 按批量拆分实装、备料、包装余料及其他支出，核对库存、单板与整批预算 |
| `compare-parts` | 逐项或组合核验替代料，按技术、库存和预算筛选后按偏好排序 |
| `optimize-cost` | 按目标复算实装差额、数量折扣和替代组合，查询可复核的采购线索 |
| `simulate` | Ngspice 手工模型或自动提取 RC 低通，核对测量边界和输入摘要 |
| `easyeda-check` | 对照专业版 ENET、工程归档及验收清单，核对器件、引脚、实例和同号焊盘 |
| `revise-easyeda` | 对照专业版基线和候选归档，核查文字、丝印、过孔和焊盘，按需渲染制造层 |
| `stencil` | 在两种 EDA 导出的顶层钢网中逐个匹配开窗，检查禁焊膏区域 |
| `verify-release` | 复核当前原生工程、契约、采购快照、制造层、钻孔、BOM 和贴片坐标 |
| `assess` | 汇总原理图版面、原生复验、跨端产物、制造包、仿真与样板实测状态 |
| `report` | 输出离线 HTML，联动装配位号和坐标，显示验收判据与实测状态 |
| `prepare-trial` | 生成与当前版本绑定的空白实测记录、判据和附件目录 |
| `record-trial` | 按版本、批号与样品封存原始实测附件、越界项、修正与复测 |

工具输出 `pass`、`fail`、`missing` 或 `manual_review`。CLI 的检查失败退出码为 1，缺证据或运行错误为 2。`manual_review` 表示仍需人工判断，原生 DRC 通过后也要看图。晶振网络来自 `contracts/pinmap.json` 的 `role = crystal_clock`。

`pinmap.json` 的 `bypass_pin` 指定同网电容焊盘，`max_distance_mm` 默认 3 mm。按原生焊盘中心量测，重复焊盘取最近一对。KiCad 方向检查针对水平、垂直和 45 度直线及非分支转角。普通信号为 6 至 8 mil，`power_trunk` 与 `usb_supply` 为 20 至 40 mil。混合供电支路用 `power`，与地网和未声明网络一同列入 `tracks.width_review`，由审图者复核铜宽和回流。

机械契约使用毫米，原点为板框外接矩形的左上角，向右、向下为正。`validate` 读取原生 `Edge.Cuts` 矩形或由四条直边和可选四分之一圆弧组成的圆角矩形，逐个比对声明的圆孔与封装圆形钻孔。额外的定位孔可以存在。缺少板框返回 `missing`，复杂轮廓返回 `manual_review`。圆角附近的板边净距仍需执行原生 DRC。

## 手册与工程约束

先将 PDF 放入产品的 `datasheets/`，在契约中登记对应位号和版本。将命令中的位号、页码及电路名替换为本产品的实际值。

```powershell
uv run fabloom datasheet products/device "supply voltage"
uv run fabloom extract-datasheet products/device U1 '1,2'
uv run fabloom constraints products/device
uv run fabloom validate products/device
uv run fabloom layout products/device
uv run fabloom simulate products/device transient
```

`contracts/constraints.json` 为可选契约。`constraints --scope electrical` 查看原理图，`--scope routing` 查看 PCB，默认检查全部已声明项目。`validate` 和 `layout` 分别在对应阶段自动执行检查。报告的 `results[].evidence` 指向 `citations`，按 `ref` 查找 `documents` 中的手册。手册、契约和仿真文件变化会影响验收指纹，修改已登记手册或契约后需重新生成制造包。`assess` 保留约束检查的待复核状态。

两种编辑器都按焊盘和网络检查晶振、去耦、`routing.placement` 与 `routing.pdn`。嘉立创专业版的直线、两点圆弧和过孔按焊盘坐标系换算为毫米。多层板按 `LAYER_PHYS.zIndex` 核对实际层序。直线网络可核对线宽、转角、长度、间距和回流缺口，含圆弧的网络需人工复核完整路径。`inspect` 的 `board.geometry_issues` 列出无法量测的原因。约束缺少必要几何时返回 `missing`，已确认的违规优先判为 `fail`。

### 固定手册版本

`extract-datasheet` 的 `pages` 为 1 至 32 个逗号分隔的物理页码。已登记手册按版本和摘要读取。新手册同时提供 `--filename`、`--revision`、`--source`，版本页可另填 `--revision-page`。`parameters` 保留原表单位和限定列，`draft` 是待合并的契约片段，逐条核对后保留原有工况与其他位号。`header` 存在时复验页码、章节、表头、原行和参数名，供电范围读取 `min` 与 `max`，绝对最大值禁作推荐工作范围。旧引文缺表头时，数值上限保留待复核状态。扫描件、跨行表头、引脚方向有歧义及外设复用均需核对原图。

从厂商产品页确认订货后缀与封装。运行 `fabloom fetch-datasheet <工程> <HTTPS直链> <文件名.pdf>` 下载到 `datasheets/`，或把已取得的 PDF 放入该目录。下载上限 64 MiB，换版使用新文件名。`datasheet` 在本地检索关键词，`--filename` 和 `--page` 可省略，`--limit` 默认 20。`quantities` 是原文中的候选数值，表格列、条件、单位和扫描页需对照原图确认。

`documents` 使用原生位号作为键，登记 `mpn`、`file`、`source`、`sha256`、可检索的 `revision` 和可选的 `revision_page`。`citations` 记录 `ref`、从 1 开始的 PDF 物理页 `page`、章节 `section`、参数及工况 `parameter`、连续引文 `quote`。核对来源、表头、保证值和脚注后才填写 `reviewed: true`。工作台自动核对原生型号、文件摘要、版本页和引文，手册对工程的适用性由复核者判断。对已登记型号做替代比较时，候选另填 `document`、`citations.pinout` 和 `citations.electrical`，两条引文均需通过复核。

### 引脚与电气

`electrical.pinmux` 按物理脚索引，`symbol` 对应原生功能名，`functions` 把可选 `role` 映射为 `in`、`out` 或 `io`。`pinmap.json` 的 `direction` 表示实际方向。同控制器中需互斥的信号在 `resources` 中填写同一个值。`reserved` 限制接线，`boot` 的 `up` 或 `down` 要有同脚 `bias` 及实际电阻连接。模组 GPIO 与 SoC 外设矩阵需分别查明。

| 项目 | 输入与判据 |
| --- | --- |
| `supplies` | `allowed_v` 为推荐工作区间，`actual_v` 包含供电容差和纹波，检查两端的最小裕量 |
| `logic` | `driver` 和 `receiver` 必须同网，`evidence` 按驱动、接收顺序填写。`voh_min_v` 减 `vih_min_v`、`vil_max_v` 减 `vol_max_v`、`drive_ma` 减 `load_ma` 均须非负 |
| `bias` | 读取实接电阻，按 `tolerance_pct` 两端核对阻值、最大灌电流及一阶 RC 的 30% 到 70% 上升时间 |
| `ratings` | 按 `rating × utilization − worst` 核对同单位额定值与使用应力 |
| `regulators` | 按输入输出压差、平均及峰值负载估算线性耗散，以 `theta_ja` 估算持续结温，需验证板级热阻 |
| `clamps` | `evidence` 依次引用钳位与绝对上限。典型值提示实测，保证上界超限报告失败 |

### 布线与工况

`routing` 的每项使用 `evidence` 关联工况依据。`power` 依据 IPC-2221 经验式和铜电阻温度系数分别计算载流与压降要求，从实布直线段取最窄宽度，`length_mm` 可额外指定设计长度下限。分支、过孔和并联铜皮需按实际路径复核。既有 `layout` 线宽规则同时生效。

| 项目 | 检查范围 |
| --- | --- |
| `returns` | 将 `layer` 的 `net` 投影至 `plane` 层实填的 `reference` 铜区，报告 `gaps` 坐标与长度。先在对应编辑器重铺铜并保存，逐层复核参考面连通性和换层回流 |
| `placement` | `pins` 指定焊盘对，`esd`、`crystal` 按 `distance_mm` 限制最大距离，`isolation` 限制最小距离。晶振检查换层过孔，实际保护路径和晶振禁铜需看图 |
| `separation` | `victim` 与 `aggressor` 同层铜边间距对比 `clearance_mm`，串扰还需结合边沿、平行长度和层间耦合复核 |
| `signals` | 按 `height_mm`、`er` 和线宽估算外层零铜厚单端微带阻抗及延迟。`impedance_ohm` 填区间，`delay_ps` 填上限，等长另填 `match_net`、`skew_mm`。内层、圆弧、差分与复杂拓扑需另行分析 |
| `pdn` | 根据 `step_a`、`duration_us`、`capacitance_uf`、`esr_mohm` 和 `ripple_mv` 计算目标阻抗以及 ESR 与放电引起的下陷。寄生电感、频域阻抗和控制环路需复核 |

嘉立创的 `POUR` 描述铺铜边界，`POURED.pourFill` 保存实际填充。回流检查要求二者按父图元编号一一匹配，支持直线多边形、无圆角矩形及其内部孔洞。含曲线、网格或描边的填充需要在原生编辑器中核实。缺少可用填充时，依赖参考面的约束标记为 `missing`。

`simulate` 默认运行标称值。手工网表的 `sweep` 使用小写参数名与 SI 数值数组，每个 `.param` 赋值独占一行。自动 RC 支路用 `tolerances_pct` 指定双向公差，例如 `{"R1":1,"C1":5}` 会运行标称值和四组边界值。最多支持 64 组边界组合。`cases` 保留每组测量、输入及网表摘要，`extrema` 给出各指标最小值与最大值。任一工况越界即失败。

两种编辑器都可以用 `lowpass` 自动提取一阶无负载 RC。程序按实际网络核对输入、串联电阻、采样脚和对地电容。KiCad 使用 `Device:R` 和 `Device:C` 符号。嘉立创需要逐脚清单和 ENET 2.0 网表，支持 `A`、`B` 等非数字引脚号。两端器件必须有明确、无冲突的阻值（`Resistance`、`阻值`、`电阻值`）或容值（`Capacitance`、`容值`、`电容值`）。仅有显示名称或位号时返回 `missing`。带额外负载、非理想源或采样动态的电路请单独准备 `.cir` 和同名 JSON 判据，使用区别于自动模型的基本名。

## 采购与制造

### 嘉立创国内询价

在嘉立创开放平台申请应用和相应的商城商品、价格、库存、SMT 或 PCB 计价权限。用环境变量 `JLC_OPENAPI_APP_ID`、`JLC_OPENAPI_ACCESS_KEY`、`JLC_OPENAPI_SECRET_KEY` 配置，或使用官方 CLI 用户目录下的 `~/.jlc-openapi-config.json` 中的 `appId`、`ak`、`sk`。环境变量优先。请求发往 `https://open-api.jlc.com`，按 JOP 签名。凭据只放在本机应用配置里。[开发指南](https://open.jlc.com/develop-guide) · [配置密钥](https://open.jlc.com/develop-guide?doc=config)

在产品规格中记录样板和量产数量、目标成本及装配方式。把位号、厂商、型号、料号、币种、带时区的采集时间、价格档、包装及库存写入 `sourcing.json`。原理图可用 `draft-contracts` 起草，库存未知填 `null`，未确认库别用 `other`。联网清单采用 `CNY` 和立创 C 编号。商城按编号批量询价、查两仓库存，并逐料核对商品 ID、型号和品牌。SMT 渠道独立返回贴装库存及售价。

```powershell
uv run fabloom price C17414 --region cn
uv run fabloom price C17414 --provider jlc-smt
uv run fabloom refresh-prices products/device latest.json --online --provider lcsc
uv run fabloom cost products/device --catalog latest.json --quantity 5 --self-assembly
uv run fabloom refresh-prices products/device --online --provider jlc-smt --cache .work/quotes
uv run fabloom refresh-prices products/device imported.json --quotes quotes.json
```

`refresh-prices` 默认在工程 `quotes/` 生成独立文件，`path` 指向新快照。指定输出时要使用新文件名。本地 `--quotes` 接受按 `sourcing.json` 格式整理的报价。工程位号、技术核验状态及免采购清单由基准提供。联网时起订量、包装倍数、贴装库别和上料费沿用工程确认值，整卷数量与拆零起订量分别核实。正式制造和复验读取工程内已确认的 `sourcing.json`。

`lcsc` 记录广东仓 `gd` 和江苏仓 `js`，任一缺失时库存合计待询。`jlc-smt` 仅用贴片仓 `smt`，自焊请选择商城渠道。`tiers` 优先使用折扣价，缺折扣价时使用 `original_tiers` 的原价。末档有数量上限时超量待询。`captured`、`source` 和 `traces` 分别记录时间、来源及请求追踪编号。默认实时请求，提供 `--cache <目录>` 后按应用、渠道及料号集合复用最近 15 分钟的完整报价。`--max-age-minutes 0` 强制刷新，`cached` 表明是否命中缓存。缓存命中保留原采集时间。

### 制板与装配费用

用 `uv run fabloom pcb-price pcb.json` 查询工艺费用。`pcb.json` 可按以下示例填写，长宽单位为厘米，板厚为毫米，铜厚为盎司。其他工艺字段按开放平台计价文档填写。

```json
{
  "orderTechnical": {
    "plateType": 1, "stencilLayer": 2, "stencilLength": 6.34, "stencilWidth": 5.23,
    "stencilCounts": 5, "stencilPly": 1.6, "cuprumThickness": 1, "testProduct": "全部测试"
  }
}
```

`cost` 和 `optimize-cost` 接受 `--pcb-spec pcb.json`，板数与 `--quantity` 一致时，将 `internetPayTotalMoney` 作为一笔 `extras.pcb` 试算。对应的 `extras.pcb` 需省略或填 `null`。核对返回的 `charges` 是否已含运费、钢网等费用，确认后将本批报价写入成本契约。SMT 物料查询只提供料价和贴装库存，另按实际报价登记上料费、贴片加工和其他费用。

### 成本目标与降本分析

用可选的 `contracts/cost.json` 保存成本目标。以下示例以人民币核算，两批的支出上限和整批费用分别填写。

```json
{
  "currency": "CNY",
  "bom_per_board": "45.00",
  "mode": "balanced",
  "premium_percent": "5",
  "self_assembly": false,
  "loss_percent": "2",
  "batches": {
    "5": {"limit": "300", "extras": {"pcb": "30", "shipping": null}},
    "100": {"limit": "4500", "extras": {"pcb": "180", "assembly": null}}
  }
}
```

`currency` 须与报价一致。单板上限 `bom_per_board` 只计实际装用的器件。批量上限 `limit` 包含采购物料、上料、供应商整单费和 `extras`。每项额外费用填整批金额，待询填 `null`。按需列入裸板、加工、外设、外壳和运费，同一费用只填一次。仅精确匹配板数时才应用对应的 `batches` 条目。

`cost` 合并同料位号，按 `loss_percent` 向上取整备料，再按起订量与包装倍数取整，按采购量选价格档。`known_reserve` 是额外备料金额，`known_surplus` 是起订和包装产生的余料金额。`drivers` 列出单板装用金额最高的五种器件。用 `--also` 对比独立采购批量，单个价格档只反映当前参考价下的数量和费用分摊。

`--self-assembly` 按自焊免计上料费，`--no-self-assembly` 恢复贴装计价，`--setup` 为缺少上料报价的扩展料指定每种费用。两条计价命令都支持用 `--bom-budget` 和 `--loss-percent` 临时试算。参数仅本次有效，制造时读取工程保存的条件。

查看 `budget` 下各项的 `remaining`，负数表示超支。待询时查看 `missing`、已知小计 `known_total` 和已知均摊 `known_per_board`。缺价时 `total` 与 `per_board` 留空，已知小计已超预算时按最低超支额报告。超支时 `cost` 返回退出码 1，只有缺项时返回 2。

要按模块分配单板物料目标，可在成本契约加入 `"modules":{"control":{"refs":["U1","C1"],"share_percent":40}}`。例中主控模块上限为 18 元。每个位号只计一次，份额合计最多 100%。按位号核算便于替换料号后复验。用 `cost <工程> --previous <旧工程>` 以相同板数复算两版网表，`changes.total_delta` 为当前减旧版，`lines` 和 `conditions` 列出单价、件数、上料费及其他费用变化。

`optimize-cost` 使用 `--target` 或工程单板物料目标。`gap_per_board` 是基准单板超支额，缺价时留空。`opportunities` 按缺价和成本贡献排列，`required_cut_percent` 为仅调整该料时达到单板目标所需的降幅。`price_breaks` 先按包装倍数取整，再比较整批采购额。`saves_money` 仅在库存够且整批材料支出下降时成立。`--discover` 联网检索前五种重点器件的型号，结果放在 `discovery`，逐项核实引脚、电气与封装后再建立候选。

`compare-parts` 按同一时点、渠道和币种比较备选。`--combine` 组合不同料号的备选，同一原料号的候选互斥。`optimize-cost --alternatives <候选清单>` 自动比较组合，最多 256 种。加 `--online` 后，用同一轮报价更新内存中的基准及候选。候选清单沿用 `captured`、`currency` 和 `candidates`，每种候选注明 `replaces`、`offer`（`refs` 留空）、`footprint`、`pinout` 和 `electrical`。已登记手册的器件还需对应的候选手册、引文和工况参数。用 `supplier_fees` 声明整单费用。

`--mode` 可覆盖成本契约的 `mode`。`economy` 按合格方案整批支出排序。默认 `balanced` 在最低合格价上浮 `premium_percent`（默认 5%）范围内优先库存能覆盖两批、代贴时非基础料种类少、最小供电裕量大，随后比较费用。`performance` 优先最大化已核验的全板最小供电裕量，缺少可比工况时返回 `manual_review`。`scores` 只表示相对成本分，核对 `ranking_basis`、`metrics`、`batch_saving` 和 `recommendation` 后决定是否改版。

```powershell
uv run fabloom cost products/device --quantity 5 --also 100 --setup 3.00
uv run fabloom cost products/device --quantity 5 --self-assembly --bom-budget 45
uv run fabloom compare-parts products/device alternatives.json --quantity 100 --combine
uv run fabloom optimize-cost products/device --target 35 --online --discover
uv run fabloom optimize-cost products/device --target 35 --alternatives alternatives.json --online --mode economy
uv run fabloom manufacture products/device products/device/production --quantity 100
uv run fabloom verify-release products/device products/device/production
uv run fabloom stencil products/device products/device/production/gerber.zip
```

`manufacture` 按保存后的实际层叠导出双层或四层板制造资料，超预算时停止发布。`verify-release` 按当前采购表和成本契约重算费用，核对输入、输出与制造清单。KiCad 工程还会重新导出贴片坐标并重建 BOM 和 CPL。`data_status` 表示自动核验结果，待询费用列在 `manual_review`。已配置成本契约时，`assess` 和离线报告会保留待补报价，实物签认后仍须补齐。契约或报价变更后，请用新目录重新导出。

`stencil` 按 `mechanical.json` 的 `anchors` 和 `stencil` 检查矩形或圆角矩形板。以板框中心线左上角为原点，各开窗的 `dx_mm` 向右、`dy_mm` 向下，长宽为旋转到板面后的毫米数。空开窗列表表示禁焊膏区域。当前支持实心矩形闪绘，区域内其他图元列为差异。未配置局部规则的工程返回 `manual_review`。

## 嘉立创 EDA 专业版

使用 `fabloom init <目录> --eda easyeda` 创建专业版工程。在官方编辑器内保存并重载，导出 ENET 2.0 网表至 `hardware/<产品名>.enet`（及可选 `.epro2` 归档），将原生 ERC/DRC 和飞线结果保存到 `audit/easyeda.json`。`contracts/easyeda.json` 的 `project_uuid` 对应网表的 `projectId`，单页填 `document`、多页填 `documents` 数组，`board` 对应 PCB 编号。`erc`、`schematic-layout`、`connectivity`、`layout`、`verify-release` 与 `report` 均直接支持专业版工程。导出制造包时先由官方工具生成 `gerber.zip`、`bom.csv`、`cpl.csv` 到独立目录，再运行 `manufacture <工程> <新目录> --easyeda-export <官方导出目录>` 完成复验封装。自动资料通过时 `verify-release` 返回 `data_status=pass` 和 `status=manual_review`，请核对钢网、热焊盘塞孔和贴装方向。改版时另存独立副本，按计划调整文字、丝印或过孔，重新铺铜并保存。过孔的 `x`、`y`、`hole_diameter` 和 `diameter` 以 mil 计，纵轴向上。

```powershell
uv run fabloom draw products/device products/device/contracts/easyeda.json --source ./official-export
uv run fabloom easyeda-check page.json --netlist device.enet --archive device.epro2
uv run fabloom schematic-layout products/device
uv run fabloom manufacture products/device products/device/production --easyeda-export ./official-export
uv run fabloom revise-easyeda page.json device.epro2 revision.json products/review --candidate candidate.epro2 --layers layers.zip
```

嘉立创的 `draw` 在临时目录只读核验，返回 `operation=verify_only`。省略 `--source` 时读取工程的 `hardware/`。核验期间文件清单或内容发生变化时，请保存后重试。

`draw`、`inspect`、版面检查和快照共用文件选择规则。目录及其子目录中有 `.esch2` 图页时，一起读取原生图页和板文件。图页或 PCB 编号与清单冲突时直接报错。缺少图页时只读取产品同名的 `.epro2` 归档，单独保存的 `.epcb2` 不参与该次核验。`easyeda-check --archive` 指定目录时按制造网表的基本名查找归档，指定文件时直接核验该归档。

`revise-easyeda` 只读核对官方编辑器另存的候选归档，返回 `operation=verify_archive`。程序按计划核对文字、丝印和新增过孔，检查器件属性、焊盘、连线、铜区边界和层叠等记录有无计划外变更。`--layers` 可选，用于渲染双面制造层。核验通过后输出独立证据目录，原生 ERC、DRC、重铺铜结果和图面仍需在官方编辑器复核。

### 实物验收与复测

用 `uv run fabloom report products/device review.html` 生成独立离线报告，输出文件位于制造包和验收输入目录之外。报告汇总工程检查和逐页版面核查。制造复验的 `data_status=pass` 且板框可定位时，KiCad 与嘉立创专业版工程均可按位号在板面和装配清单之间联动定位。底面水平镜像，坐标沿用板框原点。

KiCad 的 `render` 和 `revise-board` 自动将图面清单写入 `audit/visuals/`，整图、分区图和指定范围裁图分别登记。旧版 KiCad 渲染请重新运行 `render`。嘉立创的 `--zones` 列出分区，整图由官方编辑器导出。核实手工导出的 `audit/schematic.png` 与当前文档相符后，运行以下命令。板面可换用 `front`、`back`、`inner1` 或 `inner2`。`gerber-top`、`gerber-bottom` 另绑定 `production/gerber.zip`。

```powershell
uv run fabloom render products/device --side schematic --confirm-export
```

报告核对产品名、版本、编辑器、原生文件、嘉立创页面清单和 PNG 摘要，最多嵌入 12 张图，每张上限 4 MiB。`visual_warnings` 列出过期、损坏或未登记的手工图面。原生资料变化后请重新导图，再核实手工图面来源。图面登记和报告生成均独立于实测版本指纹。

在 `qualification.json` 中声明仿真电路、跨端产物、测量工况、单位和允许范围。先运行 `assess`，从输出取 `revision` 和 `criteria`。启用固件、外壳或上位机时，产物清单须覆盖对应目录。软件验收检查交付文件的存在和摘要，固件运行、外壳配合和协议实测在样机上记录。

模块专属的测量项可在 `checks.<项目>.module` 填写正式模块名，例如 `"module": "firmware"`。省略该字段的判据对所有版本生效。验收按交付路径的首级目录筛选产物，按模块筛选实测项，仿真启用时才运行计划内电路。当前范围至少需要一项实测判据。修改长期配置会改变工程版本指纹，复查现有制造包与实测记录时以当前指纹为准。

`assess` 和 `report` 共用 `checks.schematic_layout` 中的逐页检查结果。版面违规使验收返回 `fail`（退出码 1），优先于缺证据。缺少原理图或层次子页时，`missing` 会列出缺项。全部当前有效实测记录都通过并签认后，`reviewed_checks` 列出已签认的原理图版面、PCB 布局、契约及已通过自动复验的制造工艺待核项。报告将这些项目标为“已签认”，展开可查看原始提示。违规和缺失项仍须修正或补齐。

运行 `simulate` 或验收计划中 `circuits` 列出的电路时需要 Ngspice。`init --full` 会启用仿真模块，验收时需在 `circuits` 中指定电路。只做硬件设计时可用 `init <目录>` 创建工程。

```powershell
uv run fabloom assess products/device
uv run fabloom prepare-trial products/device measurements
uv run fabloom record-trial products/device measurements/trial.json
uv run fabloom assess products/device
```

实测 JSON 填写 `revision`、`lot`、`sample`、`operator`、带时区的 `measured_at`、`conditions`、`values`、`evidence`、`review` 和 `approved`。`values` 按项目名填写数值，定性项目用 1 表示通过、0 表示失败。`evidence` 为测量文件目录内的相对附件路径数组。`review` 记录人工审图、装配、协议和待核事项的结论，确认后将 `approved` 设为 `true`。失败或缺项也可封存。复测附上同一批次同一样品最新的 `previous` 记录编号、`correction` 和新的测量时间。结果存入产品的 `audit/trials`，重复提交同一记录返回原编号。设计、固件、外壳、判据或制造包变化会使旧记录进入 `stale`。各项检查均无失败时，缺实测记录会使 `assess` 返回 `missing`（退出码 2）。

`prepare-trial` 独占创建新目录。按 `criteria.json` 测量，在 `trial.json` 填写读数，将原始文件存入 `files` 并在 `evidence` 中逐个填写相对路径。保留空白模板作参照。归档部分测量时从 `values` 移除未测键，空值会触发校验错误。

## 开发与验证

[架构与目录](architecture.md)列出业务包的依赖方向、技能来源与本地工程存放位置。运行测试时由临时目录提供产品数据。

Python 文档字符串使用 Google 风格，段名使用 `Args`、`Returns`、`Raises`、`Yields` 和 `Attributes`，内容与工程诊断使用简体中文。代码和格式以 `pyproject.toml` 为准。运行测试时，原生检查需要 KiCad，电路仿真测试需要 Ngspice，缺少对应工具的用例会显示跳过。原生工程导入通过上方的 `draw` 命令复现。

```powershell
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest -q -ra
uv build
npm.cmd pack ./packages/cli --pack-destination dist
```

## 软件发布

[`publish.yml`](../.github/workflows/publish.yml) 在拉取请求和推送到 `main` 时验证代码、构建并测试。提交版本标签后才会创建 GitHub Release 并调用 npm。工作流在 Linux 构建一次，Windows 和 Linux 复用同一个 `.tgz` 验证版本、核心自检、Codex 与 ZCode 的技能安装、规则读取、升级和卸载。缺少 KiCad 或 Ngspice 的环境会列出跳过的测试，发布前可在装有这两个工具的机器上运行上节的完整测试。

### 首次绑定 npm

进入 [npm 包设置](https://www.npmjs.com/package/@zzqbiv05cx/fabloom/access)，找到 **Trusted Publisher**，选择 **GitHub Actions**。按下表绑定使用 GitHub 托管运行器的工作流。npm 通过 OIDC 核验仓库和工作流身份。

| 字段 | 值 |
| --- | --- |
| Organization or user | `aini123152011` |
| Repository | `Fabloom-Plus` |
| Workflow filename | `publish.yml` |
| Environment | 留空 |
| Allowed actions | 默认使用 `npm stage publish`。需要直接发布时，另外启用 `npm publish` |

### 发布新版本

1. 同步 `pyproject.toml`、`packages/cli/package.json` 中的版本和 `files` 里的 wheel 文件名，运行 `uv lock`。例如 npm 的 `1.1.0-rc.1` 对应 Python 的 `1.1.0rc1`，正式版本两端都写 `1.1.0`。
2. 将通过测试的提交推到 `main`，为该提交创建与 npm 版本匹配的 `v` 前缀标签并推送。例如 `git tag v1.1.0` 和 `git push origin refs/tags/v1.1.0`。正式版使用 `latest`，候选版使用 `rc` 并在 GitHub 标为预发布。
3. 从 [Actions](https://github.com/aini123152011/Fabloom-Plus/actions/workflows/publish.yml) 查看 `build`、`test`、`release` 和 `npm`。GitHub Release 提供 `.tgz`、`.whl` 和 `SHA256SUMS`。对比清单时可用 PowerShell 的 `Get-FileHash -Algorithm SHA256`。
4. 标签推送默认使用暂存发布。维护者在 npm 的 **Staged Packages** 核对包名、版本及文件后批准。用 `npm view @zzqbiv05cx/fabloom dist-tags` 确认渠道，再用 `npx @zzqbiv05cx/fabloom@latest --version` 验证正式版入口。

若 npm 绑定晚于首次运行，绑定后在该次运行中选择 **Re-run failed jobs**，复用已验证的发行文件。需要直接发布时，在 **Run workflow** 里选择已有的版本标签和 `publish`，并确保 npm 已允许直接发布。工作流会校验已存在的发行包摘要，摘要不一致时停止。已公开的版本需要修改内容时，请递增版本号。
