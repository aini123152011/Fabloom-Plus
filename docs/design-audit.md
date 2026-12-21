# Fabloom-Plus 设计方案核查

本页对照[设计方案](../Fabloom-Plus-设计方案.md)列出软件实现与复核入口。每次产品交付以该版本的原生文件、审图记录和实测附件为依据。

| 设计范围 | 实现与复核入口 | 需要单独确认的内容 |
| --- | --- | --- |
| 工程创建与持续改版 | 产品规格、决策、单写入者锁、快照与结构差异。[工程管理](../src/fabloom/project.py) | 候选变更是否符合需求 |
| 手册与引脚 | 原文、表头、页码、单位和物理脚绑定，复算电气裕量。[手册提取](../src/fabloom/extraction.py) · [电气检查](../src/fabloom/electrical.py) | 原厂版本、脚注、外设复用和真实工况 |
| 选型与成本 | 按基线网表核验料号与封装，计算包装、库存、阶梯价、备料与供应商费用。[采购与替代](../src/fabloom/sourcing.py) | 最新报价、交期和替代料适用性 |
| 原理图与板图 | 组合单页计划与虚线分区框，检查原理图分区/分隔线/朝向与按区裁图，核对原生连接、布局、走线、回流和机械尺寸。[工作台检查](../src/fabloom/checks.py) · [起草](../src/fabloom/drafting.py) · [改版](../src/fabloom/board.py) | 原生 ERC、DRC、图面与装配空间 |
| 嘉立创 EDA | 支持原生目录、单/多页原理图、制造包复验与归档改版核查，逐项比较实例、焊盘、文字及过孔。[专业版适配](../src/fabloom/adapters/easyeda.py) · [专业版改版](../src/fabloom/easyeda_revision.py) | 在官方编辑器执行原生检查并确认图面 |
| 仿真与制造 | 扫描 Ngspice 工况，复验制造层、钻孔、BOM、贴片坐标和局部钢网。[仿真](../src/fabloom/simulation.py) · [制造](../src/fabloom/production.py) | 模型适用范围、生产工艺和贴装方向 |
| 固件、外壳、上位机与验收 | 校验跨端契约和交付文件摘要，按产品版本封存实测与复测链。[产品验收](../src/fabloom/acceptance.py) | 样板点亮、实物配合、协议和环境测试 |

## 重复项与维护边界

- `review_design` 在一次复核内共享网表及手册核验结果，结束时比对输入摘要。下一轮重新读取磁盘，检测并发修改和过期证据。[复核入口](../src/fabloom/checks.py)
- `skills/` 维护技能源文件，`.agents/skills/` 用于工作区发现。安装器按技能目录去重，共享目录在最后一名使用者卸载时释放。[安装测试](../tests/test_workspace.py)
- npm 与 Python 发行包共用工作台和命令入口。持续集成检查安装、自检、维护和卸载，涉及宿主编辑器和仿真的用例依赖对应本机工具。[开发与验证](guide.md#开发与验证) · [发行工作流](../.github/workflows/publish.yml)
