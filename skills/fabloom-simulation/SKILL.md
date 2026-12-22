---
name: fabloom-simulation
description: 在 Fabloom 产品内准备 Ngspice 电源、RC、LED 或总线边界模型并验收测量值。
---

# 仿真验证

产品仿真任务先用 `fabloom context <工程> --stage simulation` 核对本轮范围，沿用用户指定的 `--only`。用户只要求试算已有模型时可直接调用 `simulate`，将试算结果与正式验收要求分别记录。

用 `fabloom inspect <工程>` 核对网络和阻容值。对照手册确认公差、热耗散和负载场景，记录模型简化条件。在 `simulation/` 下按电路基本名创建 JSON 判据，`metrics` 使用唯一测量名和 SI 单位闭区间。

- KiCad 和嘉立创 EDA 都支持手工模型。准备同名 `.cir` 文件，声明激励、负载和测量窗口。每个变量独占一行 `.param`，`sweep` 填写 SI 单位的离散边界。
- 两种编辑器的一阶无负载 RC 均可用独立基本名，在 JSON 中填写 `lowpass`。核对 `source`、`output`、串联电阻、对地电容和 `step_v`。按位号在 `tolerances_pct` 指定阻容双向公差百分数，为各支路设置 `_t50` 秒和 `_v` 伏判据。额外负载、ADC 采样动态和非理想源需用显式模型或实测处理。
- KiCad 核对 `Device:R`、`Device:C`。嘉立创按清单核对 ENET 2.0 两端器件，支持非数字引脚号。核实 `Resistance`、`阻值`、`电阻值` 或 `Capacitance`、`容值`、`电容值` 的数值与单位。仅有名称、位号或属性冲突时，补齐原生属性后重新导出，或准备手工模型。

执行 `fabloom simulate <工程> <基本名>`，核对测量值、越界、缺失和重复测量。多工况时检查 `cases` 和 `extrema`，记录标称值、最坏组合、输入指纹和未覆盖条件。修改后重新运行。
