---
name: fabloom-electrical
description: 使用 Fabloom 原生网表和原厂引文检查供电、电平、驱动电流、上拉电阻、器件降额、稳压器功耗与钳位裕量。
---

# 电气预算

先取得 `fabloom-datasheet` 的参数记录和 `fabloom-pinmux` 的实际方向。参照 `.fabloom/examples/constraints/contracts/constraints.json` 在工程同名文件填写 `electrical`。每条规则以 `evidence` 指向相应位号的参数，输入数值保持原表单位。工况注明来源和容差。

`supplies` 对照推荐范围和含公差的电源上下限。`logic` 按方向核对保证的 VOH、VOL、VIH、VIL、驱动和总负载。`bias` 读取实接电阻，计算双向容差、上升时间和灌电流。`ratings` 填额定值、最大应力和允许使用比例。`regulators` 分开计算稳态热耗散与短时峰值。`clamps` 核对给定脉冲下的钳位和受保护脚绝对上限。

运行 `fabloom constraints <工程> --scope electrical`。逐条报告裕量、工况和证据编号。典型钳位、热阻板条件和动态负载保留实测要求。用 `fabloom-simulation` 复核边界，修改器件后重查手册、库存和整批成本。
