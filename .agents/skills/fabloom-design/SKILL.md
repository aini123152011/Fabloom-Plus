---
name: fabloom-design
description: 在 Fabloom-Plus 中从产品需求启动硬件工程，或接手已有的 product.json 工程，梳理设计范围、约束、原生文件与跨端影响。
---

# 产品设计入口

设计前用 `fabloom-datasheet` 固定原厂参数和版本。通过 `fabloom-pinmux` 分配角色和启动状态，用 `fabloom-electrical` 核算最坏工况。布线后用 `fabloom-emc` 核对参考平面、保护、敏感区及 SI/PI 预算。用 `check_constraints` 追溯原文和实际余量。旧项目首次启用时参照 `examples/constraints/` 在副本中补齐工程契约。

从工作区根目录查找示例。已安装的工作区使用 `.fabloom/examples/` 下的参数和源码片段，完整源码仓库使用 `examples/` 下的参考产品。调用 MCP 时传入产品目录的绝对路径。在仅用 npx 临时运行的环境里，可通过安装时使用的同一 npm 包执行下文的 `fabloom` 命令。

先确认工程目录。已有工程用 `get_project_context` 读规格、决策、契约与待办，用 `inspect_design` 核对编辑器保存后的状态。遇到冲突，先定位用户的手工修改和受影响的接口，再确定本次变更范围。接入外部工具前查阅[适用范围与实测版本](references/integrations.md)。

新工程用 `fabloom init <目录>`，把供电范围、负载、信号电平、机械边界和验收条件写入 `spec.md`，只追问会影响设计选择的参数。记录选择依据、器件来源和待核实事项。涉及固件或外壳时更新对应契约，用 `validate_contracts` 检查。

KiCad 原理图工作加载相邻的 `../fabloom-schematic/SKILL.md`，检查和改版加载 `../fabloom-review/SKILL.md`。交付时列出实际生成的文件、原生回读与尚待核对的事项。

选型加载 `fabloom-sourcing`，要求给出样板和量产两种以上批量的已知采购小计、缺价、短缺及工艺差异。布局时加载 `fabloom-pcb`，验证电源和接口时加载 `fabloom-simulation`。固件、结构和数据采集分别使用 `fabloom-firmware`、`fabloom-enclosure` 和 `fabloom-companion`，在生成前用 `validate` 比对真实原生设计。

为启用的模块填写 `qualification.json`，列出仿真电路、交付文件、实测工况、单位和边界。用 `assess_product` 获取当前版本和缺失证据。固件、外壳、上位机或制造资料变化后重新验收。样板问题交给 `fabloom-review` 记录实测和复测。
