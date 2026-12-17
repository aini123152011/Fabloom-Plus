---
name: fabloom-schematic
description: 用 Fabloom-Plus 和 KiCad 10 创建可编辑原理图、按 JSON 计划核验器件和接线、回读网表或复核 ERC，适用于 Fabloom 产品工程。
---

# KiCad 原理图

复用单页模块时用 `fabloom compose` 展开 `blocks` 和 `instances`。逐个指定 `refs`、`nets` 和毫米偏移 `offset`，检查共用地、独立局部网、悬空脚与文字位置。将原组合计划交给 `draw`，保存后用原生网表核对所有实例。

用 `fabloom-datasheet`、`fabloom-pinmux` 和 `fabloom-electrical` 建立 `contracts/constraints.json`。从 `validate` 追溯到实际焊盘、电源和参数原文，核对功能和最坏工况。

1. 执行 `draw` 前用 `fabloom doctor --profile kicad` 检查官方 `kicad-cli`，缺少工具时提示用户从 https://www.kicad.org/download/ 安装 KiCad 10。先查器件手册或官方库，核对引脚、封装和电气上限，记录来源与库存查询时间。
2. 新工程使用 `fabloom init <目录>`。单页绘图计划的 `parts` 填 `reference`、`symbol`、`value`、`footprint`、毫米坐标 `at` 和可选的 `angle`、`fields`。局部模块优先直连，`wires` 每条路径混用 `R1.1` 等引脚和 `[x,y]` 拐点，在每个分叉点切段。`labels` 用网名映射到实际端点，`nets` 独立列出预期实体引脚，局部网保留前导 `/`，电源符号使用 `#` 位号。
3. 在 KiCad 官方编辑器按计划绘图并保存。运行 `fabloom draw <目录> <计划.json> --source <已保存的原生工程目录>`。要一起验收焊盘，先在 KiCad 中从原理图更新 PCB 并保存，再加 `--sync-board`。检查 ERC 和实际回读差异，禁止通过改弱预期网表绕过失败。
4. 已有图纸先 `fabloom snapshot <目录>`，交由单一 EDA 写入者编辑，保存并重载。运行 `fabloom inspect`、`fabloom erc`、`fabloom render`，各命令都传入工程目录。查看整页和局部导图，检查电源向上、地向下、无孤线、文字压线或重叠。修正后复查。
