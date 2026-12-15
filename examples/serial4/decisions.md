# 设计决策与依据

- 选用 WIZnet W5500-EVB-Pico 成品模块，复用其电源、晶振、以太网 PHY 和带磁性器件的 RJ45。两排 1×20 排母间距 17.78 mm，节距 2.54 mm。官方尺寸图标注板宽 21 mm、长 75 mm，1 脚到 USB 侧板边 1.37 mm。J1 对应 1 至 20，J2 对应 21 至 40，其中 21 脚在网口侧。GP16 至 GP21 留给网卡。官方引脚图、电路图与尺寸图见 [WIZnet](https://docs.wiznet.io/Product/Chip/Ethernet/W5500/w5500-evb-pico)。
- 采用独立的 3.3 V 串口，四个接头彼此只共地。无 SD 卡、文件系统日志、板载历史查询或离线补发。每路 TX 有常开焊桥，串联 1 kΩ，接收端启用弱上拉。单根线按 3.3 V 对地短路估算串阻耗散约 11 mW，额定 100 mW。器件逻辑电平、外设复用和 DMA 环形寻址依据 [RP2040 数据手册](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf) 的 GPIO、DMA 和 DC 特性章节。
- 每根线先经过接口旁的单向 ESD5Z3.3T1G 阴极，阳极经短过孔回到底层整面地。onsemi ESD5Z2.5T1/D Rev.13 第 1、3 页给出 SOD-523 1 脚 K、2 脚 A、反向工作电压 3.3 V、典型结电容 105 pF、5 A 典型钳位 8.4 V。钳位高于 GPIO 允许电压，需在样板量残压与误码。串阻仿真只覆盖正常逻辑摆幅。见 [原厂手册](https://www.onsemi.com/pdf/datasheet/esd5z2.5t1-d.pdf)。
- KiCad 10 官方 Connector_Generic、PinHeader、PinSocket 确认方焊盘为 1 脚，顶视 2.54 mm 连续编号。J7 用短线按信号名接屏，核实具体屏模块的电源顺序。100 kHz I²C，依赖屏端 3.3 V 上拉，建议 4.7 kΩ。J7 旁放置 100 nF。屏幕选装，基础版可省 J7、C1。采用带已焊公排针的主模块，裸模块需另备两排公针。
