# VBUS 监测支路验收记录

2026-12-14 在 Windows 上使用 Python 3.12.10、uv 0.13.15、KiCad 10.0.8、KiCad MCP 2.10.0、Codex CLI 0.177.4 和 Ngspice 47。验证对象为独立的 24 × 14 mm 双层支路板，采用外部 5 V 输入和高阻采样负载。[规格](../spec.md) · [物料和设计依据](../decisions.md)

## 工具实测

| 动作 | 实测接口 | 结果 |
|---|---|---|
| 发现与调用 | Codex `skills/list`、`mcpServerStatus/list`，Python SDK stdio | 三个技能启用，八个工具可枚举并逐一返回结构化结果 |
| 建立原生文件 | `create_project`、`add_schematic_component`、`get_schematic_pin_locations` | A5 纸张，6 个实体符号、2 个电源符号，旋转后的 R1 按实际引脚坐标连接 |
| 接线与图面 | `add_schematic_wire`、`add_schematic_net_label`、`add_schematic_text`、`autoplace_schematic_fields`、`set_schematic_property_position` | 文件模式随操作保存，独立 CLI 重新加载，网表符合绘图计划 |
| 电气检查 | `kicad-cli sch erc`、`sch export netlist --format kicadxml` | 0 错误、0 警告，3 个网络、9 个引脚 |
| 同步和布局 | `sync_schematic_to_board`、KiCad 10 `pcbnew` | 顶层 6 个封装、9 个焊盘、3 个接地过孔，底层地铜已填充 |
| 板图检查 | `kicad-cli pcb drc --schematic-parity --refill-zones`、`check_connectivity` | 0 错误、0 警告、0 未连接项、0 一致性差异，9 对引脚逐项匹配 |
| 机械契约 | `inspect_design`、`validate_contracts` | 从四条直边和四段相切圆弧回读 24 × 14 mm，契约声明的安装孔数为 0，封装圆形钻孔数为 0 |
| 变更复核 | `compare_design` 对比布局前快照 `20261214T123030Z-28587ca3` | PCB 位置、走线、过孔和铜区发生变化，原理图网表差异为零 |

| 实际网络 | 回读实体引脚 |
|---|---|
| `/VBUS` | R1.1、TP1.1 |
| `/VBUS_ADC` | C1.1、R1.2、R2.1、TP2.1 |
| `GND` | C1.2、R2.2、TP3.1 |

## 图面复核

首轮自动排版出现三处测试点位号压住符号、地网文字压线及底部文字过近标题栏。设置独立字段位置并重新导图，输入在左、输出在右、地符号向下，分支节点和文字清晰。顶层已复看三个测试点、位号、接口标记、版本、地过孔和焊盘。去除多余的顶层接地长线后，各支路就近进入底层连续地平面，板框为四个圆角。原生 DRC 未报告器件外框冲突。

[整页原理图](renders/vbus-monitor.png) · [电路局部](renders/detail.png) · [顶层铜与丝印](renders/front.png) · [底层地平面](renders/back.png)

## 仿真与审查边界

使用实际拓扑、标称阻容和理想高阻负载做直流与交流扫描。输入 4.75、5.00、5.25 V 时输出依次为 2.375、2.500、2.625 V。5.25 V 时输入电流 0.2625 mA，R1 功耗 0.6891 mW。相对通带增益下降 3.01 dB 处为 318.31 Hz。六项测量均由测试读取日志核对。[Ngspice 电路](../simulation/monitor.cir)

`kicad-happy` 交叉分析报告零项差异。原理图分析器把 `/VBUS_ADC` 归为电源轨，并提示两个网络缺少电源来源。这里 TP1 由外部供电，TP2 由 R1、R2 分压驱动，C1 用于低通，采用完整支路的仿真结果。板面未放置贴装基准点。EMC 分析器仅覆盖一个类别，给出约 2.98 GHz 板腔共振的启发式信息项，实际辐射需实测。

当前物料型号和库存记录在设计决策中。原生 MPN 字段、手册缓存与生命周期核查仍有缺口，交叉分析跳过 MPN 比较，热分析器因缺少可提取的功耗资料跳过评分。功耗依据支路计算和标称仿真。整机选型、制造、装配及实测属于后续里程碑。
