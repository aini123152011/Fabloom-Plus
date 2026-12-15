# 设计决策与依据

KiCad 10 官方 MCU_ST_STM32F0 库的 STM32F030F4Px 与 TSSOP-20 0.65 mm 封装已逐脚核对。使用片内时钟，PA0、PA1 采集，PA9 发送，PA13、PA14 调试。BOOT0 用 10 kΩ 下拉，NRST 接 100 nF。按 ST DocID024849 Rev 3 第 33、41、69 页核对 AF1 和供电，TSSOP 仅一组数字供电，VDDA 采用 10 nF 和 1 µF，VDD 采用 100 nF 和 4.7 µF。四层配置用于验证工作台的内层导出和回流复核，板厂层叠价格另询。[ST 手册](https://datasheet.lcsc.com/datasheet/pdf/52cf37f8d2f5badea9eb87185d35894b.pdf)

六种阻容均为基础库 0603，芯片 C89040 为扩展料，同系列 C32908 目录单价 1 美元且库存 2304 件，优先使用卷带 C89040。选型依据和库存时间见 sourcing.json。测试焊盘免装，钢网要求八处均无开窗。
