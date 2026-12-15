# Climate C3 验收记录

2026 年 12 月 14 日。参考板尺寸 40 × 30 mm，USB-C 中心距左边 17 mm。电源按受控 4.75 至 5.00 V 输入、100 mA 平均负载设计。射频峰值预留 500 mA，实际压降和温升待测。[规格](../spec.md) · [选型和费用](../decisions.md)

## KiCad 制造候选版

KiCad 10.0.8 重新打开原生工程，核对 26 个器件及 76 个编号引脚与网络映射。原生 ERC、含原理图一致性检查的 DRC 均为 0 错误、0 警告。逐页查看原理图和 PCB 双面，核对跨模块网络、去耦、接口与极性文字、天线禁铜、传感器下方净空及调试点。[原理图](schematic/climate.png) · [正面](sensor/front/front.png) · [背面](sensor/back/back.png) · [原生报告](sensor/native.json)

| 步骤 | 结果与证据 |
|---|---|
| 初次同步 | 空白板快照 `20261214T131250Z-f3f233c3`，供 `examples/layout_climate.py` 使用 |
| 基准布局 | J1 位于 14 mm，快照 `20261214T131930Z-df2963c6`。[检查](baseline/native.json) |
| USB-C 右移 | 首轮出现屏蔽脚、CC2 和丝印冲突。移动 J1、R2 和局部线路后通过，快照 `20261214T131939Z-984cfdba`。[首次检查](revision/first-attempt.json) · [差异](revision/difference.json) |
| 传感器净空 | 依据 SHT4x 数据表第 5.3 节在双面地铜开缺口。四个端子有焊膏开窗，中央免焊。快照 `20261214T140252Z-7f802e4f`。[仅铜区发生几何变化](sensor/difference.json) |

制造候选包源自上述 KiCad 工程，硬件丝印为 v0.2。按 5 块样板估算，每块 23 个贴装件。以 `verify-release` 回查硬件、契约、采购和交付文件指纹，核对九个 Gerber 层、钻孔文件、BOM 和 CPL。顶层焊膏中 U3 有四个 0.30 × 0.50 mm 矩形开窗，TP1 至 TP3 各为零个。装配前复核五种扩展料费用、模组 0.20 mm 热孔工艺、贴装机角度及报价时效。[复验结果](release.json) · [清单与指纹](../production/manifest.json) · [Gerber 与钻孔](../production/gerber.zip) · [BOM](../production/bom.csv) · [贴片坐标](../production/cpl.csv)

## 嘉立创专业版

使用专业版 4.1.128 与 easyeda-agent 1.25.2 导入独立工程 Fabloom Climate C3 Rev B。保存、关闭并重载原理图和 PCB，按工程编号、文档编号、供应商编号和器件实例逐一核对。26 个器件、83 个逻辑引脚和 91 个实体焊盘匹配。53 棵线网中桥接、孤线均为零。PCB 原生 DRC 通过。原理图原生检查有 0 错误、1 警告，U3 的 `ATTRMATCHCODE` 需要复核。综合检查保留 `manual_review`。另机导入后需更新工程编号并重新核验。[原生工程](../easyeda/climate.epro2) · [逐脚预期](../easyeda/page.json) · [检查](easyeda/checks.json) · [桥接](easyeda/bridge.json)

按 Sensirion 第 5.3 节将 U3 改为四端封装，移除中央焊盘、第五脚和对应悬空标记，保留 C2909890 供追溯。排除贴装后，旧版三个测试点仍生成焊膏开窗。第一轮只更改顶层焊膏扩展，回读值已写入，导出仍有开窗。第二轮将封装改为本地定义，显式指定双面的阻焊及焊膏扩展，保存重载后逐层复查。三个测试点各保留 1.6 mm 铜盘和约 1.70 mm 阻焊开口，焊膏开窗均为零。U3 钢网与 KiCad 的四开窗契约一致。[原始制造层](easyeda/layers.zip) · [钢网检查](easyeda/stencil.json)

逐页查看 Rev B 原理图和双面制造层，复核电源与地、U3、LED 极性、天线净空、按键、调试点、过孔和丝印。本次打样候选采用上方 KiCad 包。专业版归档供继续编辑，并保留原生警告和原始制造层供比对。[原理图](easyeda/schematic.png) · [顶层](easyeda/front.png) · [底层](easyeda/back.png) · [归档与手册指纹](easyeda/sha256.json)

## 0.7.0 复核

使用板框中心线坐标和原生焊盘中心复核 110 段走线，U2 与 C4、U3 与 C6、U1 输入与 C1、U1 输出与 C2 的中心距依次为 2.261、1.353、1.876 和 1.876 mm。四组均满足 3 mm 约束。更新引脚契约后重新生成 23 件贴装的制造候选包，复验通过。[当前验收报告](assessment.json)

从 Rev B 归档导入独立副本。原理图“电源去耦与启动配置”的横坐标由 75 调整到 70，PCB 版本丝印向右移动 5 mil。原生保存重载后回读 26 个器件、83 个逻辑引脚、91 个实体焊盘。桥接和孤线均为零，PCB DRC 通过。原理图零错误，保留 U3 的一条 `ATTRMATCHCODE` 警告。复看电源、地、图纸文字、天线净空、调试点、版本丝印和过孔。Gerbonara 在自动识别制造层和读取钻孔头 G90 时发出提示，已复核双面图、钢网、钻孔与原生检查。[可编辑副本](easyeda-revision/candidate.epro2) · [原理图](easyeda-revision/schematic.png) · [正面](easyeda-revision/front.png) · [背面](easyeda-revision/back.png) · [钢网](easyeda-revision/stencil.json) · [原生检查](easyeda-revision/checks.json)

## 跨端和实测

Ngspice 47 六项测量通过。80 pF、10 kΩ 及电源上升模型下 I²C 上升时间为 0.706 µs，100 pF、10.1 kΩ 总线释放时为 0.856 µs。使能延时 13.86 ms，LED 电流 1.50 mA。按独立的整机总负载模型计算，100 mA 平均负载的稳压器耗散为 0.17 W，500 mA、2 ms 脉冲期间为 0.85 W。3.3 V 电源采用理想电压源，实际压降、温升和稳压环路需要实测。[模型](../simulation/climate.cir) · [仿真记录](simulation.json) · [目录报价与费用敏感性](costs.json)

固件的三个模块通过 MicroPython 1.29.0 的 `rv32imc` 交叉编译。主机测试覆盖传感器 CRC、模拟掉线恢复、Wi-Fi 配置边界、坏帧隔离、pyserial 回环、断线退出和本机 UDP 到 CSV 回放。外壳由 CadQuery 2.6.1 生成，两实体无交叠，STEP 回读体积合格。[固件](../firmware/main.py) · [采集程序](../software/monitor.py) · [下壳](../enclosure/parts/tray.step) · [上盖](../enclosure/parts/lid.step)

1.0 实物验收仍需完成制板装配、首次上电、射频突发压降与稳态温升、下载和断电重启、无线链路、温湿度偏差以及外壳试装。D1 在 5 A 下的典型钳位为 11.6 V，U1 输入绝对最大值为 6.5 V。先用受控 4.75 至 5.00 V 电源，在 U1 输入端记录插拔过冲，再判定保护支路是否满足应用要求。记录样板批号、实测条件、问题及修正后的复测结果。[D1 手册](../datasheets/C82044.pdf) · [U1 手册](../datasheets/C51118.pdf)
