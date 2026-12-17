---
name: fabloom-simulation
description: 在 Fabloom 产品内准备 Ngspice 电源、RC、LED 或总线边界模型并验收测量值。
---

# 仿真验证

在产品的 `simulation/` 下编写 `.cir` 电路和同名 JSON 判据，声明电源阶跃的负载和测量窗口。每个变量独占一行 `.param`，`sweep` 填写 SI 单位的离散边界。自动 RC 用 `tolerances_pct` 按实际阻容位号指定双向公差百分数。执行后对照 `cases` 与 `extrema`，保留标称值、最坏组合、模型摘要和未覆盖的非线性条件。

从 `inspect` 核对真实网络和阻容值，在 `simulation/` 内准备受信任的 `.cir` 和同名 `.json`。测量名必须唯一，`metrics` 使用 SI 单位闭区间。把器件公差、热耗散和负载场景与手册核对，列明模型简化条件。

执行 `simulate <工程> <基本名>`，检查实测值、越界、缺失或重复测量。修正模型或电路后记录源文件指纹。

一阶无负载 RC 可在仿真判据中填写 `lowpass`，使用独立基本名。核对 `source`、`output` 的实际引脚、串联电阻、对地电容和 `step_v`，为每支路设置 `_t50` 秒和 `_v` 伏的判据。额外负载、ADC 采样动态和非理想源需用显式模型或实测处理。
