# 双路采样板复核

36 × 24 mm 四层板，19 个器件，48 个引脚与焊盘，51 段走线和 17 个过孔。板上贴装 11 个器件，TP1 至 TP8 为裸铜焊盘。KiCad 10.0.8 重载检查中，ERC、DRC 和原理图一致性均为零错误、零警告。两个受约束去耦焊盘到供电脚的中心距均为 1.8707 mm。[原理图检查](revision/erc.json) · [布局与回读](revision/attempt-1.json)

已逐图检查电源符号、信号引出、标号和地符号。修订中移开压线的型号文字和盖住过孔的 C2 位号，复查顶层丝印、测试点和器件边界。内层一为地，内层二为 3.3 V，底层为地。芯片使用内部时钟。[原理图](revision/schematic/sampler.png) · [顶面](revision/front/front.png) · [地平面](revision/inner1/inner1.png) · [电源平面](revision/inner2/inner2.png) · [底面](revision/back/back.png)

制造包按层叠检查 11 个 Gerber 层和钻孔，重建 BOM 与 CPL 后逐文件核对。八处测试点的钢网开窗均为零。[制造复验](release.json) · [制造清单](../production/manifest.json)

Ngspice 按网表提取两路 1 kΩ 和 100 nF，使用理想电压源与无负载输出。两路半幅延迟均为 69.3149 µs。十倍时间常数时输出分别为 0.999955 V 和 1.99991 V。实测还需覆盖信号源阻抗、元件误差、ADC 负载与 VDDA 误差。[仿真读数](inputs.json)

Zig 0.13.0 交叉编译所得 BIN 为 932 字节。已核对 SRAM 栈顶、48 个向量、Thumb 地址与 ELF 入口，两次编译的 ELF 和 BIN 摘要分别一致。实物使用 SWD、3.3 V 供电和 9600 8N1 串口，按判据记录双路 100 帧均值与原始数据。[固件构建](../build.py) · [串口格式](../firmware/protocol.md) · [实测判据](../qualification.json)

2026 年 12 月 15 日 LCSC 单档参考价下，5 块与 1000 块的已知物料小计为 4.2930 与 858.6000 美元。C89040 的每批上料费用待询。若按每批 3 美元、零损耗演算，单板分别为 1.4586 与 0.8616 美元。板费、工艺、税运另计。[报价](../sourcing.json) · [批量核算](costs.json)

当前等待样板装配、首次上电、烧录与实测。七项判据由本版本实测记录签认。[验收结果](assessment.json)
