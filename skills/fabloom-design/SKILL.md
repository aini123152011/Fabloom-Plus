---
name: fabloom-design
description: 在 Fabloom-Plus 中从产品需求启动硬件工程，或接手已有的 product.json 工程，梳理设计范围、约束、原生文件与跨端影响。
---

# 产品设计入口

设计前用 `fabloom-datasheet` 固定原厂参数和版本。通过 `fabloom-pinmux` 分配角色和启动状态，用 `fabloom-electrical` 核算最坏工况。布线后用 `fabloom-emc` 核对参考平面、保护、敏感区及 SI/PI 预算。用 `fabloom constraints` 追溯原文和实际余量。按目标产品的原生文件和原厂手册补齐工程契约。

优先执行 CLI。在源码根目录使用 `uv run fabloom`，全局安装后使用 `fabloom`，仅用 npx 时使用 `npx @zzqbiv05cx/fabloom@latest`。用子命令的 `--help` 核对参数。

先确认工程目录。已有工程用 `fabloom context` 读规格、决策、契约与待办，KiCad 工程用 `fabloom inspect`，嘉立创工程用 `fabloom easyeda-check` 核对导出文件。遇到冲突，先定位用户的手工修改和受影响的接口，再确定本次变更范围。需要编辑或原生检查时，提示用户按工程类型安装官方工具，查阅[官方工具与验证范围](references/integrations.md)。

新工程用 `fabloom init <目录>`（嘉立创专业版加 `--eda easyeda`），把供电范围、负载、信号电平、机械边界和验收条件写入 `spec.md`，只追问会影响设计选择的参数。记录选择依据、器件来源和待核实事项。涉及固件或外壳时更新对应契约，可先用 `fabloom draft-contracts <目录>` 从已保存原生工程生成契约与原理图分区草案，再用 `fabloom validate` 检查。

原理图设计（KiCad 10 或嘉立创专业版）加载相邻的 `../fabloom-schematic/SKILL.md`，坚持先划定虚线分区框再布图，并用 `fabloom schematic-layout` 核验分区可读性；检查和改版加载 `../fabloom-review/SKILL.md`。交付时列出实际生成的文件、原生回读与尚待核对的事项。

选型加载 `fabloom-sourcing`，要求给出样板和量产两种以上批量的已知采购小计、缺价、短缺及工艺差异。布局时加载 `fabloom-pcb`，验证电源和接口时加载 `fabloom-simulation`。固件、结构和数据采集分别使用 `fabloom-firmware`、`fabloom-enclosure` 和 `fabloom-companion`，在生成前用 `validate` 比对真实原生设计。

为启用的模块填写 `qualification.json`，列出仿真电路、交付文件、实测工况、单位和边界。用 `fabloom assess` 获取当前版本和缺失证据。固件、外壳、上位机或制造资料变化后重新验收。样板问题交给 `fabloom-review` 记录实测和复测。
