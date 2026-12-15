---
name: fabloom-schematic
description: 用 Fabloom-Plus 和 KiCad 10 创建可编辑原理图、从 JSON 放置元件并接线、回读网表或复核 ERC，适用于 Fabloom 产品工程。
---

# KiCad 原理图

1. 用 `fabloom doctor` 检查 KiCad 与 MCP。先查器件手册或官方库，核对引脚、封装和电气上限，记录来源与库存查询时间。
2. 新工程使用 `fabloom init <目录>`。单页绘图计划的 `parts` 填 `reference`、`symbol`、`value`、`footprint`、毫米坐标 `at` 和可选的 `angle`、`fields`。局部模块优先直连，`wires` 每条路径混用 `R1.1` 等引脚和 `[x,y]` 拐点，在每个分叉点切段。`labels` 用网名映射到实际端点，`nets` 独立列出预期实体引脚，局部网保留前导 `/`，电源符号使用 `#` 位号。
3. 运行 `fabloom draw <目录> <计划.json>`，需要同步封装时加 `--sync-board`，同步后还要布局布线。检查服务错误和实际回读差异，禁止通过改弱预期网表绕过失败。
4. 已有图纸先 `fabloom snapshot <目录>`，交由单一 EDA 写入者编辑，保存并重载。运行 `fabloom inspect`、`fabloom erc`、`fabloom render`，各命令都传入工程目录。查看整页和局部导图，检查电源向上、地向下、无孤线、文字压线或重叠。修正后复查。
