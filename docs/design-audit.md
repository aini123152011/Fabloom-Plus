# Fabloom-Plus 设计方案核查

核查日期为 2026-12-15。基线为本地 1.1.0 工作树，含尚在开发的手册、引脚、电气和布线约束。对照[设计方案](../Fabloom-Plus-设计方案.md)第一至十一章，按能否在真实输入上重现目标判断。历史工程记录与本次复测分开列出。**九个阶段均有实现，完整产品仍有未闭合的验收项。**

## 1.2.0 实施后复核

2026-12-15 在 Windows、Python 3.12、KiCad 10 和 Ngspice 环境复核。以下列出本地实现与验证结果，后续各节保留实施前基线，便于比对。

| 核查项 | 实施结果 | 证据与边界 |
|---|---|---|
| 同一轮重复读取 | `review_design` 共用网表及手册结果，结束时比对工程上下文、原生文件与手册摘要。Climate 增量契约副本的原生回读由 4 次减至 1 次，PDF 核验由 8 次减至 4 次 | 删除一份 PDF 后下一轮返回缺证，复核期间改动机械契约被拒绝。独立保存回读、原生 ERC 和 DRC 继续执行。[回归用例](../tests/test_evidence.py) |
| 手册与引脚 | 提取 AP2112、ESP32-C3、SHT4x 的参数行和可识别的物理脚。结构化引文绑定原文、章节、表头、单位和限定列，ESP32-C3 同页绝对最大值与推荐工作条件互换时核验失败 | SHT4x 原表供电范围为 1.08 至 3.6 V。未签认、扫描页、旧引文和专用外设复用需复核。[手册提取](../src/fabloom/extraction.py) |
| 替代与成本 | 共用批量计价和电气判断，按实际使用的供电、额定值证据代入候选参数。仅对通过约束的组合计算含费成本分，缺价暂缓推荐 | 低价越界候选退出排序。复杂热、启动、保护和回流条件需重新核对。历史报价按采集时间使用。[选型测试](../tests/test_evidence.py) |
| 模块与布局 | 两个指示电路实例展开为 18 个符号，公共地合并，局部网独立。用原生空板焊盘筛选 8 组位置，核对固定锚点、旋转、越界、原点重合及组合上限 | 支持单页平移和显式映射，最多 256 种位置组合。实际铜净距、器件外框与图面仍需原生复核。[组合测试](../tests/test_composition.py) |
| 技能分发 | 两个入口共用资源清单。13 个技能入口与 7 份参考资料在源码和发现目录中逐文件一致。工作区另分发 3 份工程经验 | 验证子文件的冲突、升级、补全和卸载，保留按客户端选择配置或导出的方式。[工作区测试](../tests/test_workspace.py) |
| 离线验收 | 原版 Climate C3 制造包复验通过，23 个贴装位号可定位，9 项实测待采集。实包和源码报告内容一致。用离线 Chromium 在 1366 与 390 像素宽度检查筛选、点击定位、切换板面和勾选 | 装配清单按采购位号计算，原生器件总数另含免贴装位置。更改契约导致制造复验失败时隐藏清单。增量约束风险见下一节。[报告实现](../src/fabloom/report.py) |

`uv run ruff format --check .` 检查 115 份文件，`uv run ruff check .` 和 `uv run mypy` 通过，`uv run pytest -q -ra` 共 82 项通过。构建并核对源码包、wheel 和 npm 包，npm 内置 wheel 与独立文件逐字节一致。隔离环境中全新安装及从 1.0.0 升级到 1.2.0 均通过 Codex、ZCode 配置检查、stdio 握手、24 个工具枚举和随包瞬态仿真。工作台共 41 个 CLI 命令。外部客户端的实际对话、复杂多页和专业版从零绘图、任意产品的跨端联动及样板实测仍待分别验证。

## 实施前优先处理的问题

| 影响 | 基线复现或证据 | 修正目标 |
|---|---|---|
| 高，证据误判 | `Report.require_source` 在 `PIN5 GPIO6.5 9 mA` 上接受了 5、6.5、9 三个电压限值。旧算法只比较引文中所有数字。[电气检查](../src/fabloom/electrical.py) | 按参数、单位、限定列及工况绑定，典型值和含糊表格交给人工确认 |
| 高，替代推荐 | `compare_parts` 核验封装和说明。登记手册时核验两段引文，但没有将候选的工作范围与目标工况逐项计算。字符串搜索“原生”“位号”决定基线能否推演。[选型](../src/fabloom/sourcing.py) | 基线和替代组合使用同一硬约束与成本公式，缺证项退出推荐，输出差额和理由 |
| 高，样板与保护 | Climate D1 在 5 A 下的典型钳位 11.6 V，高于 U1 的 6.5 V 绝对上限，差额 −5.1 V。两项工况的适用性和 U1 脚实际波形待核。[约束](../examples/constraints/contracts/constraints.json) | 保留风险和实测项，禁止由模拟、价格或单次签认代替 |
| 中，重复执行 | 在 Climate 临时副本合入增量契约后，跟踪 `assess_product` 得到三次检查回读和一次报价回读，四份手册分电气与布线共验证八次。替换契约后旧制造包复验按预期失败。[验收](../src/fabloom/acceptance.py) | 同一次只读复验共用数据，跨修改重新回读，结束时检查文件指纹 |
| 中，安装与知识 | `setup` 只分发 `SKILL.md`，`install-skills` 复制整目录但冲突检查只读入口。PCB 入口缺专项资料，三份经验只在源码中。[工作区](../src/fabloom/workspace.py) · [安装](../src/fabloom/integration.py) | 两种入口复用资源清单，子文件参与冲突、备份、更新与卸载检查 |

## 九阶段验收

| 阶段与路线 | 可复查的实现和验收证据 | 覆盖边界 |
|---|---|---|
| 需求分析，0.1 至 0.2 | 主技能、产品初始化、`spec.md`、`product.json` 内的 `pending` 与工程上下文。[工程](../src/fabloom/project.py) · [规格](../examples/climate/spec.md) | 可用。澄清目标、可行性与自然语言推理由宿主 Agent 执行 |
| 方案设计，0.2 | 架构、电源、接口、备选与成本依据可追溯到产品。[决策](../examples/climate/decisions.md) · [主技能](../skills/fabloom-design/SKILL.md) | 参考产品有记录，架构取舍需要工程判断 |
| 选型，0.2、0.9、1.1 | JLCPCB MCP 目录刷新、PDF 检索和版本摘要、阶梯价、备料、MOQ、包装、上料与供应商费用。[计价测试](../tests/test_sourcing.py) · [组合测试](../tests/test_sampler.py) | 有限覆盖。报价为带时间的快照。其他供应商使用输入报价。基线需手填功能矩阵和工况 |
| 原理图，0.1、0.2、0.5 | KiCad MCP 暂存绘图、保存、原生 XML 回读和 ERC。[绘图](../src/fabloom/adapters/kicad/author.py) · [验证支路](../examples/vbus-monitor/audit/review.md) | 可复现单页、单单元符号。专业版可导入归档、回读并修订图元。从空工程任意绘图及多页层次复用尚待验证 |
| 仿真，0.6、0.9、1.1 | Ngspice 手工模型、网表驱动 RC、离散工况及阻容公差扫描。[实现](../src/fabloom/simulation.py) · [故障测试](../tests/test_constraints.py) | 有限覆盖。模型有效性、边界条件、瞬态与温升仍需实物验证 |
| PCB，0.3、0.4、0.8、0.9 | 双层板局部移动、四层内层、地铜、走线避障、过孔和差异回读。[指示板](../examples/indicator/audit/review.md) · [采样板](../examples/sampler/audit/review.md) · [专业版](../examples/climate/audit/easyeda-stitch/review.md) | 受计划和端点约束。既有折点选择覆盖有限路径，复杂拓扑、混合参考平面需专项判断 |
| 自动审查，0.4 至 0.6、1.1 | 原生 ERC、DRC、一致性、机械、去耦、晶振、几何、填充铜区、图面与局部放大。[规则](../src/fabloom/checks.py) · [回流](../src/fabloom/routing.py) · [故障注入](../tests/test_revision.py) | 有限覆盖。图面由人或 Agent 逐页审查。两轮同根因暂停依赖技能及操作者。专业版 U3 仍有 `ATTRMATCHCODE` 警告 |
| 跨端，0.7 | Climate C3 固件、外壳、串口监测和 USB-C 从 14 mm 移至 17 mm 的联动改版。[跨端测试](../tests/test_climate.py) · [变更差异](../examples/climate/audit/revision/difference.json) | 参考工程覆盖。其他产品仍需按契约开发和验证，通用跨端生成及实物配合待补 |
| 生产交付，0.8 至 1.1、样板到位后 | Gerber、钻孔、BOM、CPL、钢网、版本摘要、实测模板、原始附件和复测链。[制造](../src/fabloom/production.py) · [实测标准](../examples/climate/qualification.json) | 制造候选包有软件证据。Climate、指示板、采样板均待样板实测，Climate 共九项 |

## 架构与重复项

- 第二至四章、第八章规定的职责可通过 `project.py`、`checks.py`、适配器和产品目录对应。推荐库和目标目录按功能核对。初始化模板已在 `initialize` 中生成，`pending` 已随 `product` 返回。额外的模板树、待办仓库或另一套项目模型会造成双写。[工程测试](../tests/test_workbench.py)
- 第五、六章的 13 个技能和八个优先工具均有入口。上下文、规则、契约、原生检查、连接、布局、导图和差异均注册到 MCP。CLI 与 MCP 共用 Python 业务函数。原生编辑与供应链仍依赖相应服务。[MCP](../src/fabloom/mcp.py) · [命令](../src/fabloom/cli.py)
- 第七章的重复读取分两类。保存前快照、保存后独立回读、制造复验及末尾指纹比对各自承担不同职责。同一次验收内相同阶段的网表、PDF 证据和报价参数解析可以合并。基础引脚分配与物理能力核对应共享网名和 GPIO 事实，保留各自对旧工程和扩展约束的支持。[改版](../src/fabloom/board.py)
- 第九章以独立可安装为准。原版和 Next 是参考资料。`skills/` 是技能源，`.agents/skills/` 用于仓库发现，保留两者并逐文件比对。工程历史副本用于追溯，制造指纹绑定原件。[发布工作流](../.github/workflows/publish.yml)
- 第十章的 1.0 软件发行已有跨平台测试、npm 与 wheel 构建、安装和握手流程。客户端写入配置与导出片段有不同启用方式，逐客户端真实会话仍需对应宿主环境。[安装测试](../tests/test_workspace.py)
- 第十一章的三项问题都有工程记录。Climate 在 KiCad 回读 26 个器件、76 个编号引脚，在专业版回读 26 个器件、83 个逻辑引脚、91 个实体焊盘。两种 EDA 的计数口径分别按原生清单核验。打板、装配、点亮及复测是独立验收条件。[整机复核](../examples/climate/audit/review.md) · [验收报告](../examples/climate/audit/assessment-rc1.json)
