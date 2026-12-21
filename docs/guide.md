# Fabloom-Plus 使用手册

[项目首页](../README.md) · [客户端选择](#多客户端接入) · [改版](#新建与改版) · [CLI 命令](#命令和工具) · [工程约束](#手册与工程约束) · [实物验收](#实物验收与复测)

安装与维护命令在目标工作区执行。下文使用 PowerShell，带 `uv run` 的命令从源码根目录执行。已安装命令行工具时可以直接使用 `fabloom`。

## Windows 快速开始

npm 包 `@zzqbiv05cx/fabloom` 需要 Node.js 18.17+。运行时优先使用 uv，也可以用带 venv 和 pip 的 Python 3.12+。首次启动联网安装按哈希锁定的依赖。以下命令打开 Agent 多选菜单。

```powershell
npx.cmd @zzqbiv05cx/fabloom@latest init
```

全局安装后可用 `fabloom` 命令管理多个工作区。

```powershell
npm.cmd install -g @zzqbiv05cx/fabloom@latest
fabloom setup .\my-workspace
fabloom status .\my-workspace
```

也可以下载 GitHub Release 中的 `.tgz` 到 `dist/` 后从本地文件启动。这里的 `--yes` 属于 npx。

```powershell
npx.cmd --yes --package=./dist/zzqbiv05cx-fabloom-1.2.0.tgz fabloom setup .\my-workspace
```

在目标工作区运行 `fabloom init` 或 `fabloom setup` 打开多选菜单。已检测的客户端排在前面并默认勾选，已有工作区只列出可追加的客户端。用 `↑` `↓` 移动、空格切换、`a` 全选、`n` 清空、回车确认。按 `Esc` 或 `Ctrl+C` 取消。`fabloom init --dry-run` 在确认后仅预览变更。`fabloom init <产品目录>` 创建独立硬件产品。

直接指定 `fabloom init --zcode --cursor`、`fabloom setup -a claude-code,cursor -a qwen-code` 或 `--all` 可以跳过菜单。`fabloom init -y`、`--no-interactive` 和非交互终端沿用自动检测，在未检测到客户端时使用 `universal`。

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

## 新建与改版

用 `uv run fabloom init products/device --full` 创建工程（嘉立创 EDA 专业版使用 `--eda easyeda`）。填写 `spec.md` 和 `decisions.md`，按启用模块完善 `contracts/`。已有原生文件时可运行 `uv run fabloom draft-contracts products/device` 自动起草 `pinmap.json`、`sourcing.json`、`mechanical.json` 与原理图分区建议。仅开发硬件时可省略 `--full`。已有产品可从 `context` 开始。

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

改版前运行 `uv run fabloom snapshot products/device` 保存快照。准备板图计划后用 `uv run fabloom revise-board products/device plans/board.json products/candidate` 生成独立候选。在原工程内修改时，用 `uv run fabloom compare products/device <快照编号>` 复核变化。

位置与走线控制点按板框中心线左上角计，向右、向下为正，单位毫米。`relative_to` 支持已定位的父器件。`angle` 是逆时针角度。`traces.nodes` 可混用焊盘名与坐标。局部移动会重接以顶面焊盘中心为端点的直线。未通过检查且有可选择的折点时，从快照恢复后尝试另一种引出方向。`expected_sha256` 可绑定源板版本。输出目录的 `audit/revision` 含计划、检查、差异和原生导图。失败时查看源工程 `audit/failed-*`。目视复核后再选用候选板。[坐标与分支诊断](../knowledge/lessons/board-origin-and-branches.md)

四层板在计划和机械契约的 `inner_planes` 中按层序指定两个内层网络。`clearance_mm` 用于筛选避开异网铜的折点。重铺铜并保存后，逐层复核净距和回流。

## 命令和工具

| CLI 子命令 | 读取内容或检查范围 |
|---|---|
| `context` | 规格、待办、决策、契约和原生文件摘要 |
| `rules` | 用 `--stage`、`--component`、`--scope` 筛选规则 |
| `fetch-datasheet` | 将指定的原厂 HTTPS 直链下载到工程手册目录，返回摘要与页数 |
| `datasheet` | 在本地 PDF 中按关键词、文件名和物理页检索引文与数值片段 |
| `extract-datasheet` | 按指定页提取有表头的参数行、物理脚与 GPIO 待核草案 |
| `compose` | 展开单页模块实例，校验位号、网络映射和预期端点 |
| `constraints` | 核对型号、摘要、引文及引脚、电气和实布约束 |
| `validate` | 引脚唯一性、同网电平、原理图映射、板框尺寸、孔位与孔径、孔间重叠、协议正文 |
| `inspect` | 原生网表、板框、圆形钻孔、封装、位置、焊盘、走线、过孔和铜区 |
| `schematic-layout` | 逐页检查原理图标题栏与版本一致性、虚线分区框、分隔线、框重叠、器件落框、分页密度、标签拥挤与电源朝向 |
| `draft-contracts` | 从原生工程反推 `pinmap`、`sourcing`、`mechanical` 草案及原理图推荐分区方案 |
| `connectivity` | 逐项比较网表节点与焊盘网络，实际铜连接由 DRC 检查 |
| `layout` | 重新铺铜后执行原生 DRC、原理图一致性、转角、线宽、去耦距离与晶振过孔检查 |
| `revise-board` | 在双层或四层独立候选上布局、改版、重接、回读、对比和导图 |
| `render` | `--side schematic`（支持 `--zones` 按分区框自动裁图）、`front`、`back`、`inner1` 或 `inner2`，`--region` 重复四次传入左、上、宽、高，单位毫米 |
| `compare` | 按快照标识读取文件变化及结构化前后值 |
| `cost` | 合并同料位号、MOQ 和包装取整、库存、阶梯单价、按料上料费及待询项 |
| `compare-parts` | 逐项或组合核验替代料，合并备料及供应商整单费用后排序 |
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

`pinmap.json` 的 `bypass_pin` 指定同网电容焊盘，`max_distance_mm` 默认 3 mm。按原生焊盘中心量测，重复焊盘取最近一对。方向检查针对水平、垂直和 45 度直线及非分支转角。普通信号为 6 至 8 mil，`power_trunk` 与 `usb_supply` 为 20 至 40 mil。混合供电支路用 `power`，与地网和未声明网络一同列入 `tracks.width_review`，由审图者复核铜宽和回流。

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
| `returns` | 对 `layer` 上的 `net` 走线投影至 `plane` 层实填 `reference` 铜区，报告 `gaps` 坐标。运行前在 KiCad 中重铺铜并保存，逐层复核回流连通性 |
| `placement` | `pins` 指定焊盘对，`esd`、`crystal` 按 `distance_mm` 限制最大距离，`isolation` 限制最小距离。晶振检查换层过孔，实际保护路径和晶振禁铜需看图 |
| `separation` | `victim` 与 `aggressor` 同层铜边间距对比 `clearance_mm`，串扰还需结合边沿、平行长度和层间耦合复核 |
| `signals` | 按 `height_mm`、`er` 和线宽估算外层零铜厚单端微带阻抗及延迟。`impedance_ohm` 填区间，`delay_ps` 填上限，等长另填 `match_net`、`skew_mm`。内层、圆弧、差分与复杂拓扑需另行分析 |
| `pdn` | 根据 `step_a`、`duration_us`、`capacitance_uf`、`esr_mohm` 和 `ripple_mv` 计算目标阻抗以及 ESR 与放电引起的下陷。寄生电感、频域阻抗和控制环路需复核 |

`simulate` 默认运行标称值。手工网表的 `sweep` 使用小写参数名与 SI 数值数组，每个 `.param` 赋值独占一行。自动 RC 支路使用 `tolerances_pct`，例如 `{"R1":1,"C1":5}`。支持标称值和最多 64 种离散组合。`cases` 保留每组测量、输入及网表摘要，`extrema` 给出各指标最小值与最大值。任一工况越界即失败。`lowpass` 按原生网表确认输入、串联电阻、输出和对地电容。自动模型与手工网表各用独立的电路名。

## 采购与制造

在 `sourcing.json` 中记录位号、厂商、型号、料号、币种、时间、价格档、包装及库存。用 `refresh-prices products/device latest.json --quotes quotes.json` 核实新报价，再将 `--catalog latest.json` 传给 `cost`。`--setup` 以报价币种计入每种扩展料的上料费。缺价或库存未知时查看 `missing` 和 `known_per_board`。

`compare-parts` 按同一时点、同一币种比较备选，按 `--loss-percent` 备料后执行包装和 MOQ 取整。`--combine` 组合不同料号的备选，同一原料号的候选互斥。用 `supplier_fees` 声明整单费用。核对 `batch_saving`、技术依据和 `recommendation` 后再下单。

```powershell
uv run fabloom cost products/device --quantity 100 --setup 3.00
uv run fabloom compare-parts products/device alternatives.json --quantity 100 --combine
uv run fabloom manufacture products/device products/device/production --quantity 100
uv run fabloom verify-release products/device products/device/production
uv run fabloom stencil products/device products/device/production/gerber.zip
```

`manufacture` 按保存后的实际层叠导出双层或四层板制造资料，通过复验后才发布。`verify-release` 重新从 KiCad 导出贴片坐标，按当前采购表重建 BOM 和 CPL，逐文件核对输入、输出与批量费用。`pass` 表示制造资料一致，待询费用列在 `manual_review`。旧包如果缺少契约指纹，请用新目录重新导出。

`stencil` 按 `mechanical.json` 的 `anchors` 和 `stencil` 检查矩形或圆角矩形板。以板框中心线左上角为原点，各开窗的 `dx_mm` 向右、`dy_mm` 向下，长宽为旋转到板面后的毫米数。空开窗列表表示禁焊膏区域。当前支持实心矩形闪绘，区域内其他图元列为差异。未配置局部规则的工程返回 `manual_review`。

## 嘉立创 EDA 专业版

使用 `fabloom init <目录> --eda easyeda` 创建专业版工程。在官方编辑器内保存并重载，导出 ENET 2.0 网表至 `hardware/<产品名>.enet`（及可选 `.epro2` 归档），将原生 ERC/DRC 和飞线结果保存到 `audit/easyeda.json`。`contracts/easyeda.json` 的 `project_uuid` 对应网表的 `projectId`，单页填 `document`、多页填 `documents` 数组，`board` 对应 PCB 编号。`erc`、`schematic-layout`、`connectivity`、`layout`、`verify-release` 与 `report` 均直接支持专业版工程。导出制造包时先由官方工具生成 `gerber.zip`、`bom.csv`、`cpl.csv` 到独立目录，再运行 `manufacture <工程> <新目录> --easyeda-export <官方导出目录>` 完成复验封装。改版时另存独立副本，按计划调整文字、丝印或过孔，重新铺铜并保存。过孔的 `x`、`y`、`hole_diameter` 和 `diameter` 以 mil 计，纵轴向上。

```powershell
uv run fabloom easyeda-check page.json --netlist device.enet --archive device.epro2
uv run fabloom schematic-layout products/device
uv run fabloom manufacture products/device products/device/production --easyeda-export ./official-export
uv run fabloom revise-easyeda page.json device.epro2 revision.json products/review --candidate candidate.epro2 --layers layers.zip
```

`--layers` 可选，用于渲染双面图。归档核对一致后，请在官方编辑器内执行原生检查，复核警告和图面。

### 实物验收与复测

用 `uv run fabloom report products/device review.html` 生成独立离线报告，输出文件位于制造包和验收输入目录之外。报告自动汇总工程检查、原理图分区核查，并内嵌 `audit/` 与 `audit/renders/` 中的视觉审图 PNG（支持切换与点击放大）。制造包复验通过且板框可定位时，KiCad 与嘉立创专业版工程均可按位号在板面和装配清单之间联动定位。底面水平镜像，坐标沿用板框原点。

在 `qualification.json` 中声明仿真电路、跨端产物、测量工况、单位和允许范围。先运行 `assess`，从输出取 `revision` 和 `criteria`。启用固件、外壳或上位机时，产物清单须覆盖对应目录。软件验收检查交付文件的存在和摘要，固件运行、外壳配合和协议实测在样机上记录。

`assess` 和 `report` 共用 `checks.schematic_layout` 中的逐页检查结果。版面违规使验收返回 `fail`（退出码 1），优先于缺证据。缺少原理图或层次子页时，`missing` 会列出缺项。全部当前有效实测记录都通过并签认后，`reviewed_checks` 列出已签认的原理图版面、PCB 布局和契约待核项。报告将这些项目标为“已签认”，展开可查看原始提示。违规和缺失项仍须修正或补齐。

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
