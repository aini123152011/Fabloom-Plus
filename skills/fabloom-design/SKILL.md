---
name: fabloom-design
description: 在 Fabloom-Plus 中从自然语言需求创建硬件产品、调整交付范围、确定工程契约，或协调原理图和 PCB 等跨阶段变更。
---

# 产品设计入口

源码目录用 `uv run fabloom`，全局安装用 `fabloom`，临时运行用 `npx @zzqbiv05cx/fabloom@latest`。按需检查[官方工具与验证范围](references/integrations.md)。

- 产品目标或技术路线待定时进入[需求探索](../fabloom-brainstorm/SKILL.md)。从上次工作恢复、交接或核对手工改动时进入[接续工程](../fabloom-continue/SKILL.md)。
- 新工程用 `fabloom init <目录>`，默认只交付硬件。嘉立创专业版加 `--eda easyeda`。将供电、负载、信号电平、机械边界、批量、预算和验收条件写进 `spec.md`，在 `decisions.md` 记录取舍和待核项。
- 已有工程先用 `fabloom modules list <工程>` 核对长期范围。用户明确增加或取消交付时用 `modules enable` 或 `modules disable`，可选 `simulation`、`firmware`、`enclosure`、`software`（别名 `companion`）。新建时可重复指定 `--module`。
- 用户说“这次只做硬件”时，给本轮 `continue`、`context`、`impact` 和 `stage-check` 逐次加 `--only hardware`。USB-C 开孔、天线净空、下载口和串口电平归入板级约束。只在要求交付相应成果时进入可选阶段。
- 用 `fabloom context <工程> --stage <阶段>` 读规格、决策、契约和本轮 `active_modules`，按 `skills` 加载专业资料。用 `fabloom inspect <工程>` 核对原生设计。改版前核对手工变动，保存原生快照。可用 `draft-contracts` 起草跨端契约。

跨阶段工作用 `fabloom task create <工程> <编号> <目标> --stage <阶段> --scope <位号或接口>` 登记，下游用 `--depends-on <编号>` 关联。用 `context <工程> --task <编号>` 查看规则和依赖。根据 `lesson_refs` 核实经验的来源和工况，逐项复核 `LESSON_` 建议。

按任务加载专业资料。

- [手册](../fabloom-datasheet/SKILL.md)固定型号与引文，[电气](../fabloom-electrical/SKILL.md)核对引脚、启动状态和最坏工况。[采购](../fabloom-sourcing/SKILL.md)按样板和量产数量核算成本，已确认目标写进 `contracts/cost.json`，按模块填写 `refs` 和 `share_percent`。
- [原理图](../fabloom-schematic/SKILL.md)先划区再布图，跨工程复用时读[模块发布与组合](../fabloom-schematic/references/modules.md)。[PCB](../fabloom-pcb/SKILL.md)处理布局、布线和 EMC。
- [仿真](../fabloom-simulation/SKILL.md)、[固件](../fabloom-firmware/SKILL.md)、[外壳](../fabloom-enclosure/SKILL.md)和[采集软件](../fabloom-companion/SKILL.md)按本轮任务调用。在 `qualification.json` 登记电路、交付文件、实测工况、单位和边界，专属判据填写 `module`。

修改与交付按[工程复核](../fabloom-review/SKILL.md)核对影响、证据和人工判据。交接前运行 `impact` 和 `stage-check`，用 `task update` 记录结论、证据和下一步。
