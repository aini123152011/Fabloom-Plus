---
name: fabloom-brainstorm
description: 在 Fabloom-Plus 中把模糊的硬件产品构想收敛为可核算的技术路线、预算和验收条件，适用于首版需求探索和有多种实现路径的改版。
---

# 需求探索和路线选择

首版默认按硬件探索。把接口预留写进板级约束。用户明确要求交付仿真、固件、外壳或上位机时，按[设计入口](../fabloom-design/SKILL.md)配置相应模块。临时限定硬件时，读取上下文和阶段自检均加 `--only hardware`。

先调查能从工程得出的事实。已有工程执行 `fabloom context <工程>` 和 `fabloom task list <工程>`，读规格、架构、契约、决策和已有任务资料。有原生文件时按编辑器回读，核对手工改动。发现已有探索任务就沿用。新构想先明确使用者、场景和首版最需要解决的问题。需要把工作保存为产品时用 `fabloom init <工程>`，嘉立创专业版加 `--eda easyeda`。

一次只追问一个会改变方案的决策。给出推荐、可选做法以及对成本、功耗、体积或开发周期的具体影响。沿用已明确的要求，可逆假设写明依据。用户仅要建议时直接给出取舍。已有明确改动时转入对应专业技能。

用 `fabloom brainstorm <工程> <编号> "<目标>" --question "<关键问题>"` 创建探索任务。问题可省略。将情境、范围和假设写进任务目录的 `requirements.md`，把可计算条件和按优先级排列的问题写入 `proposal.json`。用户回答后更新条件，移除已解决的问题。结合手册和供应链证据提出有实质区别的路线，按综合偏好依次填写。需要字段和核算规则时读[方案输入](references/proposal.md)。

优先从 `context --stage brainstorm` 的 `modules` 或 `fabloom module list <工程> --query <用途>` 检索能复用的模块。按[电路模块的发布和复用](../fabloom-schematic/references/modules.md)生成组合计划，给候选路线填 `assembly`，检查各路电源余量、模块占板包络和共用物料费用。

执行 `fabloom feasibility <工程> <编号>`。有候选采购清单时优先用 `--online` 核对嘉立创国内报价，参考 [fabloom-sourcing](../fabloom-sourcing/SKILL.md)。报告硬冲突、待询金额、工程余量与风险。结合使用场景判断推荐项，注明手工估算的条件和待验证项。有硬冲突先调整方案或澄清约束。选定后回填 `selected` 和 `reason` 再复算。

把确定的需求和验收条件写入 `spec.md`，模块分工、供电和接口写入 `architecture.md`，选择与放弃的原因写入 `decisions.md`。更新适用的正式契约。复杂方案按需补充任务内的 `design.md`、`plan.md` 和 `research/`。用 `fabloom task update <工程> <编号> --status done --note "<结论>" --evidence tasks/<编号>/proposal.json` 留下依据。后续工作通过 `task create` 声明依赖，按 [fabloom-design](../fabloom-design/SKILL.md) 进入专业阶段。
