# Fabloom-Plus 设计方案核查

本页对照[架构与目录](architecture.md)列出软件实现与复核入口。每次产品交付以该版本的原生文件、审图记录和实测附件为依据。

| 设计范围 | 实现与复核入口 | 需要单独确认的内容 |
| --- | --- | --- |
| 工程创建与持续改版 | 产品规格、决策、单写入者锁、快照与结构差异。[工程管理](../src/fabloom/project/context.py) | 候选变更是否符合需求 |
| 手册与引脚 | 原文、表头、页码、单位和物理脚绑定，复算电气裕量。[手册提取](../src/fabloom/sourcing/extraction.py) · [电气检查](../src/fabloom/engineering/electrical.py) | 原厂版本、脚注、外设复用和真实工况 |
| 选型与成本 | 按基线网表核验料号与封装，计算包装、库存、阶梯价、备料与供应商费用。[采购与替代](../src/fabloom/sourcing/selection.py) | 最新报价、交期和替代料适用性 |
| 原理图与板图 | 组合单页计划与虚线分区框，检查原理图分区/分隔线/朝向与按区裁图，核对原生连接、布局、走线、回流和机械尺寸。[工作台检查](../src/fabloom/verification/review.py) · [起草](../src/fabloom/design/drafting.py) · [改版](../src/fabloom/design/board.py) | 原生 ERC、DRC、图面与装配空间 |
| 嘉立创 EDA | 支持原生目录、单/多页原理图、制造包复验与归档改版核查，逐项比较实例、焊盘、文字及过孔。[专业版适配](../src/fabloom/adapters/easyeda/backend.py) · [专业版改版](../src/fabloom/design/easyeda_revision.py) | 在官方编辑器执行原生检查并确认图面 |
| 仿真与制造 | 扫描 Ngspice 工况，复验制造层、钻孔、BOM、贴片坐标和局部钢网。[仿真](../src/fabloom/engineering/simulation.py) · [制造](../src/fabloom/manufacturing/verification.py) | 模型适用范围、生产工艺和贴装方向 |
| 固件、外壳、上位机与验收 | 校验跨端契约和交付文件摘要，按产品版本封存实测与复测链。[产品验收](../src/fabloom/acceptance/assessment.py) | 样板点亮、实物配合、协议和环境测试 |

## 检查与证据边界

- `models` 定义回读与契约模型，`engineering` 负责量测，`rules` 执行约束，`verification` 组合原生检查和证据。架构测试核对目录、适配器隔离和包级、模块级循环依赖。[架构检查](../tests/test_architecture.py)
- 两个编辑器共享焊盘距离、晶振过孔、走线、间距及回流检查。嘉立创按物理层序转换毫米制走线，按 `POURED` 实填结果恢复直线边界和孔洞。圆弧路径需人工复核，缺少可量测的几何时报告具体原因。[几何转换](../src/fabloom/adapters/easyeda/geometry.py) · [布局检查](../src/fabloom/verification/layout.py)
- 两种编辑器共用一阶无负载 RC 模型与公差扫描。嘉立创使用清单和 ENET 两端阻容属性，KiCad 使用原生库符号。导入和改版共用输入指纹与隔离暂存，嘉立创候选归档由官方编辑器另存。[仿真测试](../tests/test_constraints.py) · [导入和改版](../src/fabloom/design/workflow.py)
- 制造包的 `data_status` 控制报告装配定位，嘉立创钢网和方向待核项由本版实测签认覆盖。工程、制造包或实测判据变化后重新验收。[制造复验](../src/fabloom/manufacturing/verification.py) · [跨命令测试](../tests/test_easyeda_flow.py)
- 审图清单记录原生版本、图面、裁剪信息和图片摘要。报告读取经校验的图片，跳过原因随报告返回。[图面登记](../src/fabloom/verification/visuals.py) · [离线报告](../src/fabloom/reporting/report.py)
- `validate`、`layout`、`constraints` 和整机复核按需读取契约、网表、板图与手册，返回前比对本轮输入。规则接收已解析的数据。制造包复验复用本轮设计，独立复验时重新回读，KiCad 坐标均重新导出比对。[单次检查](../src/fabloom/verification/inputs.py) · [规则执行](../src/fabloom/rules/constraints.py)
- `skills/` 维护技能源文件，`.agents/skills/` 用于工作区发现。安装器按技能目录去重，共享目录在最后一名使用者卸载时释放。[安装测试](../tests/test_workspace.py)
- npm 与 Python 发行包共用工作台和命令入口。持续集成检查安装、自检、维护和卸载，涉及宿主编辑器和仿真的用例依赖对应本机工具。[开发与验证](guide.md#开发与验证) · [发行工作流](../.github/workflows/publish.yml)
