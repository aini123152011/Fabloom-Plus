---
name: fabloom-pinmux
description: 在 Fabloom 中检查 MCU 物理引脚、GPIO 复用、外设冲突、输入输出方向、保留脚和上电启动偏置。
---

# 引脚分配

先用 `fabloom-datasheet` 找出目标封装引脚表、外设矩阵、启动绑带和保留脚。模组与裸芯片分别核对。用 `fabloom inspect` 确认 `functions` 和 `nets`，检查固件实际初始化顺序与引脚分配。

在 `contracts/pinmap.json` 指定 `pin`、`net`、`role`、`direction`、`voltage_v`，控制器另填 `gpio`。在 `contracts/constraints.json` 的 `electrical.pinmux` 以位号和物理脚号为键登记 `symbol`、`evidence` 和 `functions`。方向用 `in`、`out`、`io`。同一独占信号的所有候选脚使用相同 `resources` 值，例如 `UART0.TX`。保留脚设 `reserved`，启动脚设 `boot` 并用 `bias` 指定实际电阻和偏置电源。

运行 `fabloom validate <工程>` 和 `fabloom constraints` 的 `electrical` 范围。处理同脚重复、角色错配、方向冲突、启动上下拉和原生映射差异。用样板核对复位期间的电平、保持时间和下载模式。核对尚未纳入矩阵的所有已用引脚。
