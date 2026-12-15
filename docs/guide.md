# Fabloom-Plus 使用手册

[项目首页](../README.md) · [客户端配置](#多客户端接入) · [改版](#新建与改版) · [命令与 MCP](#命令和工具) · [Climate C3](#climate-c3-工作流) · [四层板](#四层采样板) · [固件与外壳](#固件采集与外壳)

安装与维护命令在你的目标工作区执行。带 `uv run` 和 `examples/` 的示例从 Fabloom-Plus 源码根目录执行。示例使用 PowerShell，首次运行前请执行 `uv sync --locked`。

## Windows 快速开始

npm 包 `@zzqbiv05cx/fabloom` 需要 Node.js 18.17+。运行时优先使用 uv，也可以用带 venv 和 pip 的 Python 3.12+。首次启动联网安装按哈希锁定的依赖。以下命令打开 Agent 多选菜单。

```powershell
npx.cmd @zzqbiv05cx/fabloom@latest init
```

全局安装后可用 `fabloom` 命令管理多个工作区。

```powershell
npm.cmd install -g @zzqbiv05cx/fabloom@latest
fabloom setup .\my-workspace
fabloom mcp status .\my-workspace
```

也可以下载 GitHub Release 中的 `.tgz` 到 `dist/` 后从本地文件启动。这里的 `--yes` 属于 npx。

```powershell
npx.cmd --yes --package=./dist/zzqbiv05cx-fabloom-1.2.0.tgz fabloom setup .\my-workspace
```

在目标工作区运行 `fabloom init` 或 `fabloom setup` 打开多选菜单。已检测的客户端排在前面并默认勾选，已有工作区只列出可追加的客户端。用 `↑` `↓` 移动、空格切换、`a` 全选、`n` 清空、回车确认。按 `Esc` 或 `Ctrl+C` 取消。`fabloom init --dry-run` 在确认后仅预览变更。`fabloom init <产品目录>` 创建独立硬件产品。

直接指定 `fabloom init --zcode --cursor`、`fabloom setup -a claude-code,cursor -a qwen-code` 或 `--all` 可以跳过菜单。`fabloom init -y`、`--no-interactive` 和非交互终端沿用自动检测，在未检测到客户端时使用 `universal`。

## 多客户端接入

15 个客户端支持写入项目级 MCP 配置。安装后重新打开工作区，按客户端提示信任目录、批准服务。在 Git 仓库中，Copilot CLI 和 Claude Code 可以共用 `.mcp.json`。

| 客户端标识 | 项目配置 | 技能路径 |
|---|---|---|
| `codex` | `.codex/config.toml` | `.agents/skills` |
| `zcode` | `.zcode/config.json` 或已有的 `zcode.json` | `.zcode/skills` |
| `claude-code` | `.mcp.json` | `.claude/skills` |
| `copilot-cli` | `.mcp.json` | `.agents/skills` |
| `cursor` | `.cursor/mcp.json` | `.agents/skills` |
| `github-copilot` 或 `vscode` | `.vscode/mcp.json` | `.agents/skills` |
| `gemini-cli` | `.gemini/settings.json` | `.agents/skills` |
| `opencode` | `opencode.json` 或已有的 `opencode.jsonc` | `.agents/skills` |
| `kilo` | `kilo.json` 或已有的 `kilo.jsonc` | `.agents/skills` |
| `qwen-code` | `.qwen/settings.json` | `.qwen/skills` |
| `roo` | `.roo/mcp.json` | `.roo/skills` |
| `kiro-cli` | `.kiro/settings/mcp.json` | `.kiro/skills` |
| `antigravity` | `.agents/mcp_config.json` | `.agents/skills` |
| `devin` | `.devin/mcp_config.json` | `.devin/skills` |
| `droid` | `.factory/mcp.json` | `.agents/skills` |

ZCode 用户在目标工作区运行 `fabloom setup --zcode`。安装器在原生配置的 `mcp.servers` 中注册 `fabloom`。若原生配置没有服务，且项目已有 `.agents/mcp.json`，安装器沿用其 `mcpServers`，保留其他服务的可见性。重新开启 ZCode 会话后，在「设置 → MCP」检查连接，使用 `fabloom-design` 开始设计。

以下入口安装项目技能并生成 `.fabloom/import/<标识>.json`。在对应客户端的 MCP 设置里合并 `fabloom` 节点，升级后重新导入，卸载时手动移除已导入的服务。

| 客户端标识 | 接入方式 |
|---|---|
| `windsurf`、`trae`、`trae-cn`、`qoder`、`codebuddy`、`lingma`、`augment` | 在客户端的 MCP 设置中导入本地 stdio 服务，命令和参数见片段中的 `mcpServers.fabloom` |
| `cline` | 在 MCP Servers 的配置页合并片段，CLI 可指定 `CLINE_MCP_SETTINGS_PATH` |
| `kimi-code-cli` | `kimi --mcp-config-file .fabloom/import/kimi-code-cli.json` |
| `amp`、`zed` | 分别合并 `amp.mcpServers` 和 `context_servers` 下的 `fabloom` 项 |
| `continue` | 按客户端配置格式填写 `name`、`command`、`args`，使用片段中的服务名、命令和参数 |
| `universal` | 其他支持 Agent Skills 和 stdio MCP 的客户端使用 `.agents/skills` 和通用片段 |

`fabloom agents` 列出每个入口的技能目录、配置文件与检测结果。`fabloom mcp status` 的 `clients` 字段反映配置文件状态，`mcp` 字段来自本机 Fabloom 服务的真实握手及 `get_design_rules` 调用。客户端内的授权和工具可见性需在各自的会话里确认。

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

`setup` 可追加客户端。`repair` 按当前版本补齐缺失的技能、示例和服务。`uninstall` 省略客户端时移除全部受管项，共用目录和服务由最后一个使用者释放。安装、升级、修复、卸载均支持 `--dry-run`。

`.fabloom/manifest.json` 记录版本、客户端、文件归属和摘要。安装前已有且内容相同的文件归用户所有。已有配置仅合并 `fabloom` 服务，保留其他字段与注释。遇到本地修改时整批停止，核对 `conflicts` 后重试。升级涉及的原技能、示例与清单保存在 `.fabloom/backups/`。`.fabloom/examples/` 包含 12 份参考参数和源码片段，完整产品及实测证据见源码仓库。

npm 运行环境按内容摘要保存在 `%LOCALAPPDATA%\Fabloom\runtimes`，可通过 `FABLOOM_DATA_DIR` 指定数据根目录。配置中的 Python 路径指向持久环境，清理 npx 缓存后仍可启动 MCP。换机器后在新机器上执行 `fabloom update` 刷新本地路径。

### Python 与源码开发

单独安装 `wheel` 时，可在新环境检查工作台。`doctor` 默认还会检查本机的 KiCad 和 KiCad MCP 接入。

```powershell
uv venv --python 3.12 .venv-fabloom
uv pip install --python .venv-fabloom/Scripts/python.exe dist/fabloom_plus-1.2.0-py3-none-any.whl
.\.venv-fabloom\Scripts\fabloom.exe setup .\my-workspace --claude --cursor
.\.venv-fabloom\Scripts\fabloom.exe doctor
```

在工作台根目录打开 PowerShell。需要 Python 3.12+、uv、带官方符号和封装库的 KiCad 10。绘图还需要 Node.js 和已构建的 KiCad MCP Server。设置 `KICAD_MCP_SERVER` 指向构建后的 `dist/index.js`，或通过 `draw --server` 指定入口。`KICAD_CLI` 和 `KICAD_PYTHON` 可分别指定命令行程序和含 `pcbnew` 的解释器。

```powershell
uv sync --locked
uv run fabloom doctor
uv run fabloom inspect examples/vbus-monitor
uv run fabloom erc examples/vbus-monitor
uv run fabloom connectivity examples/vbus-monitor
uv run fabloom layout examples/vbus-monitor
```

工作区包含 13 个技能，覆盖总设计、选型、手册、引脚、电气、原理图、PCB、EMC、仿真、审查、固件、外壳与配套软件。Windows 下安装 Codex CLI 后，以下命令可从项目根目录启动带有本工作台 MCP 的会话。脚本向本次 Codex 进程传入工作目录和 `uv run --locked fabloom-mcp`。已经信任此目录的 Codex 客户端也可以读取项目级配置。[启动脚本](../integrations/codex.ps1) · [项目配置](../.codex/config.toml)

```powershell
.\integrations\codex.ps1 mcp get fabloom
.\integrations\codex.ps1
```

在新会话里可以直接提出需求。

> 用 $fabloom-design 审查 examples/vbus-monitor。重新读取实际网表，核对 TP2 的分压和滤波支路，列出 PCB 和原理图的差异，给出原生检查和图面复核证据。

> 用 $fabloom-schematic 在新目录 products/monitor 创建 5 V 高阻采样支路。参照 examples/vbus-monitor.json 的引脚和封装，先核对符号库，绘图后逐引脚回读，运行 ERC 并检查导图。

其他工作区可在本仓库运行 `uv run fabloom install-skills <工作区>`。如检测到同名技能有本地修改，命令会报告冲突路径。其他 stdio 客户端可配置命令 `uv` 和参数 `run --project <本工作台绝对路径> --locked fabloom-mcp`，调用工具时传入产品根目录的绝对路径。

## 新建与改版

```powershell
uv run fabloom init products/monitor
uv run fabloom draw products/monitor examples/vbus-monitor.json --sync-board
uv run fabloom render products/monitor
uv run fabloom snapshot products/monitor
```

`init` 生成独立产品目录，包含 `product.json`、规格、决策、契约、硬件和审查目录。`--full` 增加仿真、固件、外壳及配套软件目录和契约输入。产品名称默认取目录名，含空格时可用 `--name` 指定原生文件名。已有 KiCad 产品可将同名的原生工程和本地库放在初始化后的 `hardware/` 中，再运行 `inspect`。

`draw` 仅在空硬件目录发布新设计。输入采用单页单单元符号，`parts` 的 `at`、`fields`、`labels` 和 `notes` 坐标以毫米计。`wires` 使用 `位号.引脚` 和中间折点，连接点需显式分段。`nets` 列出独立预期，局部网带 `/` 前缀，电源符号从实体引脚表中排除。输入冲突、原生 ERC 错误或回读偏差会中止发布。`--sync-board` 额外执行封装同步，生成的 PCB 仍需布局布线。[完整绘图计划](../examples/vbus-monitor.json)

在单页上复用电路时，把普通绘图计划放进 `blocks`，为每个实例指定模块名 `block`、毫米平移量 `offset`、全部位号映射 `refs` 和全部网络映射 `nets`。电源位号也要映射，电源网保持原名。局部网通过同名标签连接，独立支路须改名。`compose` 可先预览，`draw` 直接接收同一份组合输入。下例在临时文件中生成两组指示电路。

```powershell
$block = Get-Content examples/indicator.json -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
$instances = foreach ($index in 1,2) {
    $refs = @{}
    $nets = @{}
    foreach ($ref in $block.parts.reference) { $refs[$ref] = "${ref}${index}" }
    foreach ($net in $block.nets.Keys) {
        $nets[$net] = if ($net.StartsWith('/')) { "${net}_${index}" } else { $net }
    }
    @{block='led'; offset=@(0, (101.6 * ($index - 1))); refs=$refs; nets=$nets}
}
$drawing = Join-Path ([IO.Path]::GetTempPath()) ("led-" + [guid]::NewGuid() + ".json")
@{paper='A3'; blocks=@{led=$block}; instances=$instances} | ConvertTo-Json -Depth 32 | Set-Content -Encoding utf8 $drawing
uv run fabloom compose $drawing
```

`revise-board` 使用 KiCad 的 Python 和 `pcbnew` 读写独立候选目录。首次布局设置 `create`，在机械契约中填写板宽和板高，给全部器件指定顶面位置。示例可用下列命令从空目录复现。每次使用新的输出目录。

初次布局且已列出 `traces` 时，可在 `place.D1` 增加 `"alternatives": [[6, 0], [6, 2]]`。候选与 `at` 共用坐标系，含原位置最多枚举 256 种组合。先排除原点越界、重合和移动固定锚点的方案，再根据实际焊盘旋转和指定折点估算水平、垂直及 45 度路径总长，结果见 `optimization`。器件外框、铜净距和布线可行性仍由候选工程的原生检查及图面复核判定。

```powershell
uv run fabloom init products/led-source --name indicator
Copy-Item examples/indicator/contracts/*.json products/led-source/contracts
Copy-Item examples/indicator/sourcing.json,examples/indicator/spec.md,examples/indicator/decisions.md,examples/indicator/product.json,examples/indicator/qualification.json products/led-source
Copy-Item examples/indicator/simulation products/led-source/simulation -Recurse
uv run fabloom draw products/led-source examples/indicator.json --sync-board
uv run fabloom revise-board products/led-source examples/indicator-board.json products/led
uv run fabloom revise-board products/led examples/indicator-move.json products/led-adjust
uv run fabloom manufacture products/led products/led/production --quantity 100
uv run fabloom verify-release products/led products/led/production
```

位置与走线控制点按板框中心线左上角计，向右、向下为正，单位毫米。`relative_to` 支持已定位的父器件。`angle` 是逆时针角度。`traces.nodes` 可混用焊盘名与坐标。局部移动会重接以顶面焊盘中心为端点的直线。未通过检查且有可选择的折点时，从快照恢复后尝试另一种引出方向。`expected_sha256` 可绑定源板版本。输出目录的 `audit/revision` 含计划、检查、差异和原生导图。失败时查看源工程 `audit/failed-*`。目视复核后再选用候选板。[新板计划](../examples/indicator-board.json) · [相对移动](../examples/indicator-move.json) · [坐标与分支诊断](../knowledge/lessons/board-origin-and-branches.md)

早期 VBUS 监测支路另提供专用布局脚本。使用 KiCad 自带的 Python 和初次同步后的板文件，输出至新路径。

```powershell
$kiPython = Join-Path (Split-Path (Get-Command kicad-cli).Source) 'python.exe'
& $kiPython examples/layout_vbus.py products/monitor/hardware/monitor.kicad_pcb products/monitor/candidate.kicad_pcb
uv run fabloom compare examples/vbus-monitor 20261214T123030Z-28587ca3
```

手工改版前保存图纸并关闭编辑器，用 `snapshot` 记录基准，再由单个写入者修改、保存和重载。用 `compare <产品目录> <快照标识>` 核对涉及的器件、焊盘、走线、过孔和铜区。仅文件摘要变化时仍需检查文字、图形和工程设置。每次验证后复看 `render` 生成的图。

## 命令和工具

| CLI 子命令 | MCP 工具 | 读取内容或检查范围 |
|---|---|---|
| `context` | `get_project_context` | 规格、待办、决策、契约和原生文件摘要 |
| `rules` | `get_design_rules` | 用 `--stage`、`--component`、`--scope` 筛选规则 |
| `fetch-datasheet` | CLI | 将指定的原厂 HTTPS 直链下载到工程手册目录，返回摘要与页数 |
| `datasheet` | `search_datasheets` | 在本地 PDF 中按关键词、文件名和物理页检索引文与数值片段 |
| `extract-datasheet` | `extract_datasheet` | 按指定页提取有表头的参数行、物理脚与 GPIO 待核草案 |
| `compose` | `compose_drawing` | 展开单页模块实例，校验位号、网络映射和预期端点 |
| `constraints` | `check_constraints` | 核对型号、摘要、引文及引脚、电气和实布约束 |
| `validate` | `validate_contracts` | 引脚唯一性、同网电平、原理图映射、板框尺寸、孔位与孔径、孔间重叠、协议正文 |
| `inspect` | `inspect_design` | 原生网表、板框、圆形钻孔、封装、位置、焊盘、走线、过孔和铜区 |
| `connectivity` | `check_connectivity` | 逐项比较网表节点与焊盘网络，实际铜连接由 DRC 检查 |
| `layout` | `check_layout` | 重新铺铜后执行原生 DRC、原理图一致性、转角、线宽、去耦距离与晶振过孔检查 |
| `revise-board` | `revise_board` | 在双层或四层独立候选上布局、改版、重接、回读、对比和导图 |
| `render` | `render_design` | `--side schematic`、`front`、`back`、`inner1` 或 `inner2`，`--region` 重复四次传入左、上、宽、高，单位为毫米 |
| `compare` | `compare_design` | 按快照标识读取文件变化及结构化前后值 |
| `cost` | `estimate_cost` | 合并同料位号、MOQ 和包装取整、库存、阶梯单价、按料上料费及待询项 |
| `compare-parts` | `compare_parts` | 逐项或组合核验替代料，合并备料及供应商整单费用后排序 |
| `simulate` | `simulate` | Ngspice 手工模型或自动提取 RC 低通，核对测量边界和输入摘要 |
| `easyeda-check` | `easyeda_check` | 专业版原生器件与引脚、封装实例、重复焊盘及两份原生检查 |
| `revise-easyeda` | `revise_easyeda` | 导入独立副本，调整原理图文字与板面丝印、新增过孔、重铺铜，保存重载后核验和导出 |
| `stencil` | `check_stencil` | 在两种 EDA 导出的顶层钢网中逐个匹配开窗，检查禁焊膏区域 |
| `verify-release` | `verify_release` | 复核当前原生工程、契约、采购快照、制造层、钻孔、BOM 和贴片坐标 |
| `assess` | `assess_product` | 汇总原生复验、跨端产物、制造包、仿真与样板实测状态 |
| `report` | `review_report` | 输出离线 HTML，联动装配位号和坐标，显示验收判据与实测状态 |
| `prepare-trial` | `prepare_trial` | 生成与当前版本绑定的空白实测记录、判据和附件目录 |
| `record-trial` | `record_trial` | 按版本、批号与样品封存原始实测附件、越界项、修正与复测 |

工具输出 `pass`、`fail`、`missing` 或 `manual_review`。CLI 的检查失败退出码为 1，缺证据或运行错误为 2。`manual_review` 表示仍需人工判断，原生 DRC 通过后也要看图。晶振网络来自 `contracts/pinmap.json` 的 `role = crystal_clock`。

`pinmap.json` 的 `bypass_pin` 指定同网电容焊盘，`max_distance_mm` 默认 3 mm。按原生焊盘中心量测，重复焊盘取最近一对。方向检查针对水平、垂直和 45 度直线及非分支转角。普通信号为 6 至 8 mil，`power_trunk` 与 `usb_supply` 为 20 至 40 mil。混合供电支路用 `power`，与地网和未声明网络一同列入 `tracks.width_review`，由审图者复核铜宽和回流。[四组去耦约束](../examples/climate/contracts/pinmap.json)

机械契约使用毫米，原点为板框外接矩形的左上角，向右、向下为正。`validate` 读取原生 `Edge.Cuts` 矩形或由四条直边和可选四分之一圆弧组成的圆角矩形，逐个比对声明的圆孔与封装圆形钻孔。额外的定位孔可以存在。缺少板框返回 `missing`，复杂轮廓返回 `manual_review`。圆角附近的板边净距仍需执行原生 DRC。

## 手册与工程约束

在源码根目录复制一份 Climate C3 工程做验证，示例只覆盖声明的位号和工况。已安装工作区中的参考配置位于 `.fabloom/examples/constraints/`，完整的原生工程、手册和历史签认随源码提供。[引脚契约](../examples/constraints/contracts/pinmap.json) · [手册与约束](../examples/constraints/contracts/constraints.json)

```powershell
$demo = Join-Path ([IO.Path]::GetTempPath()) ("climate-" + [guid]::NewGuid())
Copy-Item examples/climate $demo -Recurse
Copy-Item examples/constraints/contracts/*.json "$demo/contracts"
Copy-Item examples/constraints/simulation/* "$demo/simulation"
uv run fabloom datasheet $demo SDA --filename C2909890.pdf --page 17
uv run fabloom extract-datasheet $demo U2 '11,21'
uv run fabloom extract-datasheet $demo U3 '9,17'
uv run fabloom constraints $demo
uv run fabloom validate $demo
uv run fabloom layout $demo
uv run fabloom simulate $demo transient
```

`contracts/constraints.json` 为可选契约。`constraints --scope electrical` 查看原理图，`--scope routing` 查看 PCB，默认检查全部已声明项目。`validate` 和 `layout` 分别在对应阶段自动执行检查。报告的 `results[].evidence` 指向 `citations`，按 `ref` 查找 `documents` 中的手册。手册、契约和仿真文件变化会影响验收指纹，修改已登记手册或契约后需重新生成制造包。`assess` 保留约束检查的待复核状态。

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

示例假设 3.2 至 3.4 V 供电、40 ℃ 环境、100 pF 总线、1% 电阻和 35 µm 铜厚。D1 在 5 A 脉冲下的典型钳位为 11.6 V，U1 的绝对最大输入为 6.5 V，差额为 −5.1 V。应在 U1 输入脚实测插拔瞬态。示例引文保留人工复核，预期结果为 `manual_review`。

### 布线与工况

`routing` 的每项使用 `evidence` 关联工况依据。`power` 依据 IPC-2221 经验式和铜电阻温度系数分别计算载流与压降要求，从实布直线段取最窄宽度，`length_mm` 可额外指定设计长度下限。分支、过孔和并联铜皮需按实际路径复核。既有 `layout` 线宽规则同时生效。

| 项目 | 检查范围 |
| --- | --- |
| `returns` | 对 `layer` 上的 `net` 走线投影至 `plane` 层实填 `reference` 铜区，报告 `gaps` 坐标。运行前在 KiCad 中重铺铜并保存，逐层复核回流连通性 |
| `placement` | `pins` 指定焊盘对，`esd`、`crystal` 按 `distance_mm` 限制最大距离，`isolation` 限制最小距离。晶振检查换层过孔，实际保护路径和晶振禁铜需看图 |
| `separation` | `victim` 与 `aggressor` 同层铜边间距对比 `clearance_mm`，串扰还需结合边沿、平行长度和层间耦合复核 |
| `signals` | 按 `height_mm`、`er` 和线宽估算外层零铜厚单端微带阻抗及延迟。`impedance_ohm` 填区间，`delay_ps` 填上限，等长另填 `match_net`、`skew_mm`。内层、圆弧、差分与复杂拓扑需另行分析 |
| `pdn` | 根据 `step_a`、`duration_us`、`capacitance_uf`、`esr_mohm` 和 `ripple_mv` 计算目标阻抗以及 ESR 与放电引起的下陷。寄生电感、频域阻抗和控制环路需复核 |

`simulate` 默认运行标称值。手工网表的 `sweep` 使用小写参数名与 SI 数值数组，每个 `.param` 赋值独占一行。自动 RC 支路使用 `tolerances_pct`，例如 `{"R1":1,"C1":5}`。支持标称值和最多 64 种离散组合。`cases` 保留每组测量、输入及网表摘要，`extrema` 给出各指标最小值与最大值。任一工况越界即失败。示例以线性等效源、ESR 和输出电容模拟 100 mA 至 500 mA 负载阶跃。[模型](../examples/constraints/simulation/transient.cir) · [扫描判据](../examples/constraints/simulation/transient.json)

## Climate C3 工作流

从工作台根目录运行下面的命令。`compare` 接受旧快照编号，复核 USB-C 右移和传感器净空修订。`simulate` 需要可调用的 Ngspice。制造候选包和新报价均需独立的输出路径。

```powershell
uv run fabloom validate examples/climate
uv run fabloom erc examples/climate
uv run fabloom connectivity examples/climate
uv run fabloom layout examples/climate
uv run fabloom compare examples/climate 20261214T131930Z-df2963c6
uv run fabloom simulate examples/climate climate
uv run fabloom cost examples/climate --quantity 100 --setup 3.00
uv run fabloom compare-parts examples/climate examples/climate/alternatives.json --quantity 1000 --setup 3.00
uv run fabloom stencil examples/climate examples/climate/audit/easyeda/layers.zip
uv run fabloom verify-release examples/climate examples/climate/production
uv run fabloom manufacture examples/climate products/climate-lot --quantity 100
```

`manufacture` 按保存后的实际层叠导出双层或四层板制造资料，通过复验后才发布。`verify-release` 重新从 KiCad 导出贴片坐标，按当前采购表重建 BOM 和 CPL，逐文件核对输入、输出与批量费用。`pass` 表示制造资料一致，待询费用列在 `manual_review`。旧包如果缺少契约指纹，请用新目录重新导出。[本次复验](../examples/climate/audit/release.json)

`stencil` 按 `mechanical.json` 的 `anchors` 和 `stencil` 检查矩形或圆角矩形板。以板框中心线左上角为原点，各开窗的 `dx_mm` 向右、`dy_mm` 向下，长宽为旋转到板面后的毫米数。空开窗列表表示禁焊膏区域。当前支持实心矩形闪绘，区域内其他图元列为差异。未配置局部规则的工程返回 `manual_review`。[参考契约](../examples/climate/contracts/mechanical.json)

采购按厂商、型号和 LCSC 编号回查实际位号。`cost` 对每个料号计算整批需求、包装取整、可用库存和价格档。`--setup` 为每种扩展料每批的假设费用，单位采用报价币种。资料缺失时 `per_board` 为空，`known_per_board` 仍给出已知小计并返回退出码 2。配置 `JLCPCB_MCP_URL` 后可用 `uv run fabloom refresh-prices examples/climate products/latest.json` 获取独立快照，随后把 `--catalog products/latest.json` 传给 `cost`。[器件取舍和报价依据](../examples/climate/decisions.md)

用嘉立创专业版打开独立工程，确保 `easyeda health` 能识别项目。`uv run fabloom easyeda-check examples/climate/easyeda/page.json` 通过本地连接器核对原理图和 PCB。项目另存或导入产生新编号时，以 `easyeda project info` 和 `easyeda doc ls` 提供的清单更新 `page.json` 的 `project`、`project_uuid`、`document` 和 `board`。导入副本可能沿用相同文档编号，优先按工程 UUID 定位。原生警告会使综合结果进入 `manual_review`，从 `drc.violations` 查阅规则和位号。

`compare-parts` 采用同一币种和报价时间。每次推演替换一种现用订货编号的所有位号，按 `--loss-percent` 额外备料后执行包装和 MOQ 取整。先核原生料号、封装、引脚和电气依据。再按完整批次成本排序。`batch_saving` 为基准减候选的整批费用，`recommendation` 为空表示尚不能推荐。千板假设下 R2 比同规格 R3 少 192.80 美元，TECH PUBLIC 稳压器需重新核验输入和压差。[备选清单](../examples/climate/alternatives.json) · [实际比较](../examples/climate/audit/alternatives.json)

### 组合备料

替代已登记手册的料号时，按原契约的证据编号在 `parameters` 中填写候选原厂引文。每条使用目标位号及候选表格的 `page`、`section`、`parameter`、`quote`、`header` 和 `reviewed`。例如 `supplies[].evidence` 为 `vdd` 时，填写 `parameters.vdd` 的保证电压范围。`technical` 保留原工况和重新计算的裕量。引脚复用、启动、热和保护等关联条件须重新核对，证据不足的方案退出排名。`scores` 为可行方案最低整批成本除以当前整批成本再乘 100，保留两位小数。缺价时暂缓推荐。只提供传统报价的工程沿用原核验口径，评分仅表示指定批量下的相对成本。

`compare-parts --combine` 对每个 `replaces` 选择保留基准或选一种替代。默认最多比较 256 种组合，含基准。候选键使用本次询价内唯一的订货编号。`offer.supplier` 默认 LCSC，其他渠道填写报价方名称。`supplier_fees` 按名称指定整单运费等固定费用，同一家只收一次。LCSC 沿用目录价假设，默认整单费用为零，其他渠道须显式填写。`setup` 是每种料的上料费，`known_total` 是含整单费用的已知批次小计。缺项时查看各方案的 `missing`。技术核验未通过和库存不足的方案排除在排序之外。

下例使用虚拟第二供应商检验临界价格。千板条件下，单独换任一种电容都需要额外支付 6 美元整单费用。两种电容合单后共节省 2.40 美元。实际采购前须换成同一报价时间和币种的真实询价，核对原厂型号与工艺。[演算条件](../examples/sampler/alternatives-scenario.json)

```powershell
uv run fabloom compare-parts examples/sampler examples/sampler/alternatives-scenario.json --combine --quantity 1000 --setup 3.00
```

### 嘉立创副本改版

通过 `easyeda health` 获取当前窗口编号，替换以下命令末尾的 `WINDOW_ID`。归档是输入基线，操作只写入带独立编号的新工程。原理图位置使用编辑器坐标，PCB 丝印使用 mil。每个图元必须匹配编号、原文和原位置。导入后等待文档就绪，写入一次并核对回执，保存、重载后复查工程、页面、位置、制造网表、焊盘、桥接和原生 DRC。输出含前后属性、归档、制造层和双面图，操作未确认时先核对保留的宿主副本和现场。[示例计划](../examples/climate/easyeda/revision.json) · [可编辑副本](../examples/climate/audit/easyeda-revision/candidate.epro2) · [原生结果](../examples/climate/audit/easyeda-revision/checks.json)

```powershell
uv run fabloom revise-easyeda examples/climate/easyeda/page.json examples/climate/easyeda/climate.epro2 examples/climate/easyeda/revision.json products/eda-review WINDOW_ID
uv run fabloom stencil examples/climate products/eda-review/layers.zip
uv run fabloom revise-easyeda examples/climate/easyeda/page.json examples/climate/easyeda/climate.epro2 examples/climate-stitch.json products/eda-stitch WINDOW_ID
```

过孔计划的 `x`、`y`、`hole_diameter`、`diameter` 均为 mil，纵轴向上。核验工程和页面、已有铜环位置与计划网名后逐孔写入，重铺所有铜区，保存重载后用原生精度复读全部过孔。Climate 副本新增两颗 GND 缝合孔，原理图保留 U3 的一项警告。[计划](../examples/climate-stitch.json) · [副本复核](../examples/climate/audit/easyeda-stitch/review.md)

### 实物验收与复测

运行 `uv run fabloom report examples/climate dist/climate-review.html` 生成独立的离线报告。输出需选用制造包和验收输入目录之外的新文件名。报告沿用 `assess` 状态，当前 Climate 工程因缺少样板记录返回退出码 2。制造包复验通过且板框可定位时，按板面、位号、型号和料号筛选贴装件，点击清单或板面标记联动定位。板面以实际焊盘中心和器件原点示意，底面水平镜像，位置仍为板框坐标。装配勾选仅在本页有效。正式结论使用下述带原始附件的实测记录。

在 `qualification.json` 中声明仿真电路、跨端产物、测量工况、单位和允许范围。先运行 `assess`，从输出取 `revision` 和 `criteria`。启用固件、外壳或上位机时，产物清单须覆盖对应目录。软件验收检查交付文件的存在和摘要，固件运行、外壳配合和协议实测在样机上记录。[Climate 验收计划](../examples/climate/qualification.json) · [指示板验收计划](../examples/indicator/qualification.json)

```powershell
uv run fabloom assess examples/climate
uv run fabloom prepare-trial examples/climate measurements
uv run fabloom record-trial examples/climate measurements/trial.json
uv run fabloom assess examples/climate
```

实测 JSON 填写 `revision`、`lot`、`sample`、`operator`、带时区的 `measured_at`、`conditions`、`values`、`evidence`、`review` 和 `approved`。`values` 按项目名填写数值，定性项目用 1 表示通过、0 表示失败。`evidence` 为测量文件目录内的相对附件路径数组。`review` 记录人工审图、装配、协议和待核事项的结论，确认后将 `approved` 设为 `true`。失败或缺项也可封存。复测附上同一批次同一样品最新的 `previous` 记录编号、`correction` 和新的测量时间。结果存入产品的 `audit/trials`，重复提交同一记录返回原编号。设计、固件、外壳、判据或制造包变化会使旧记录进入 `stale`。缺实测记录时 `assess` 返回 `missing`，退出码为 2。

`prepare-trial` 独占创建新目录。按 `criteria.json` 测量，在 `trial.json` 填写读数，将原始文件存入 `files` 并在 `evidence` 中逐个填写相对路径。保留空白模板作参照。归档部分测量时从 `values` 移除未测键，空值会触发校验错误。

## 四层采样板

`inner_planes` 在板图计划及机械契约中按层序写入 `GND` 与 `+3V3`。`clearance_mm` 启用相对异网图元的候选折线筛选，最终净距和回流仍需查看原生检查和各层图面。`lowpass` 通过原生 XML 确认输入、串联电阻、采样端和对地电容，再按标称值仿真。手工 `.cir` 和自动模型分别使用独立的基本名。[板图计划](../examples/sampler-board.json) · [仿真判据](../examples/sampler/simulation/inputs.json) · [复核记录](../examples/sampler/audit/review.md)

```powershell
uv run fabloom validate examples/sampler
uv run fabloom simulate examples/sampler inputs
uv run --with ziglang==0.13.0 python examples/sampler/build.py
uv run fabloom verify-release examples/sampler examples/sampler/production
uv run fabloom assess examples/sampler
```

## 固件、采集与外壳

`uv run python examples/climate/build.py` 从已核验契约生成 GPIO 常量。使用支持 ESP32-C3 的 MicroPython 固件，选择 UART0 控制台。将 3.3 V 串口适配器的 TX 接 TP1、RX 接 TP2、GND 接 TP3，板端独立从 USB-C 供电。按住 BOOT 后复位进入下载模式。下面用 `COM5` 代表实际串口，`mpremote` 在设备已经安装 MicroPython 后使用。

```powershell
uv run --with mpremote mpremote connect COM5 fs cp examples/climate/firmware/pins.py examples/climate/firmware/sensor.py examples/climate/firmware/main.py :
uv run --with mpremote mpremote connect COM5 reset
uv run --with cadquery==2.6.1 python examples/climate/enclosure/case.py products/parts
```

设备上可选的 `wifi.json` 包含 `ssid`、`password`、`host` 和整数 `port`。`host` 为接收端 IPv4 地址，默认端口为 51440。缺少配置时走串口。上位机从标准输入、串口或 UDP 收到有效记录后按 UTC 写出 CSV，异常帧进入标准错误流。串口按 115200 bit/s、8N1 打开，超长行丢弃至换行。设备断开时以退出码 2 结束，重新连接后用新文件继续采集。[通信协议](../examples/climate/contracts/protocol.md)

```powershell
Get-Content samples.jsonl | uv run python examples/climate/software/monitor.py > samples.csv
uv run --with pyserial python examples/climate/software/monitor.py --serial COM5 > uart.csv
uv run python examples/climate/software/monitor.py --udp 51440 > climate.csv
```

外壳脚本在输出目录的父目录下暂存模型，检查壳体相交、实体有效性和 STEP 回读体积。成品模型在 `examples/climate/enclosure/parts`，USB-C 中心和传感器开孔读取同一份机械契约。

## 开发与验证

Python 文档字符串使用 Google 风格，段名使用 `Args`、`Returns`、`Raises`、`Yields` 和 `Attributes`，内容与工程诊断使用简体中文。代码和格式以 `pyproject.toml` 为准。运行测试时，原生检查需要 KiCad，电气测试需要 Ngspice，缺少对应工具的用例会显示跳过。端到端绘图通过上方的 `draw` 命令复现。

```powershell
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest -q -ra
uv build
npm.cmd pack ./packages/cli --pack-destination dist
```

## 软件发布

[`publish.yml`](../.github/workflows/publish.yml) 在拉取请求和推送到 `main` 时验证代码、构建并测试。提交版本标签后才会创建 GitHub Release 并调用 npm。工作流在 Linux 构建一次，Windows 和 Linux 复用同一个 `.tgz` 验证版本、核心自检、Codex、ZCode 和 MCP 握手。缺少 KiCad 或 Ngspice 的环境会列出跳过的测试，发布前可在装有这两个工具的机器上运行上节的完整测试。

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
