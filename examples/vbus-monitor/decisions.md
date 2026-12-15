# 设计决策与依据

## 2026-12-14 适配器验收用例

选取独立分压滤波支路，覆盖水平、垂直符号、实际引脚定位、折线、分叉、局部标签、全局地和封装同步。输入与输出采用 KiCad 10 官方 `Connector:TestPoint` 单无源引脚 1，对应 `TestPoint:TestPoint_Pad_D1.5mm` 焊盘 1。R、C 均按官方 Device 库引脚 1 和 2 连接。

本次通过 JLCPCB MCP 查询基础库及经济型贴装支持，记录的是查询当时的库存。测试焊盘由板厂制成。

| 位号 | 厂商料号 | 规格 | 嘉立创编号 | 查询库存 |
|---|---|---|---|---:|
| R1、R2 | UNI-ROYAL 0603WAF1002T5E | 10 kΩ ±1%，100 mW，0603 | [C25804](https://www.lcsc.com/product-detail/C25804.html) | 44,435,985 |
| C1 | YAGEO CC0603KRX7R9BB104 | 100 nF ±10%，50 V，X7R，0603 | [C14663](https://www.lcsc.com/product-detail/C14663.html) | 35,778,131 |

截止频率按戴维南电阻 10 kΩ ∥ 10 kΩ = 5 kΩ 计算。直流稳态下最坏单只电阻功耗小于 0.70 mW。器差、电容直流偏压和 ADC 动态负载会改变实际频响。
