---
name: fabloom-pcb
description: 在 Fabloom 中从原生网表布局、布线、铺铜、调整丝印并验证双层或四层 PCB 的改版和制造输出。
---

# 布局与生产

已同步的空板可在 `place` 内按位号指定 `alternatives`。连同原位最多 256 种组合。先确认板框、固定锚点、相对定位和 `traces`，再比较 `optimization` 的估算长度及入选位置。按原生 DRC、器件外框、去耦距离与实际走线复核候选。

按任务加载 [布局](references/placement.md)、[走线](references/routing.md)、[电源与回流](references/power.md)、[晶振](references/crystal.md)、[丝印](references/silkscreen.md) 和 [视觉复核](references/visual-review.md)。单独改丝印时只读后两份。已安装的工程经验位于工作区 `.fabloom/knowledge/lessons/`，源码工作区使用 `knowledge/lessons/`。

在 `contracts/constraints.json` 的 `routing.power` 指定实网名、电流、成品铜厚、温升、环境温度和压降预算。`layout` 报告载流与压降分别要求的最小线宽，结合既有线宽规范取严。调用 `fabloom-emc` 逐层核对实填铜、敏感线间距、保护和 SI/PI 预算。

安装工作区中的 `examples/` 路径从 `.fabloom/examples/` 查找。脚本用于参考布局方法，实际改版使用目标产品的原生文件和契约。

运行 `snapshot`，固定板框、孔位、板边接口与天线净空。预留器件外框和返修空间，按信号流布置主芯片和外围，最近的去耦电容距电源脚控制在 2 至 3 mm 以内。核对 ESD 回路和晶振下方铜皮。常规信号 6 至 8 mil，主电源 20 至 40 mil，过渡用 45 度或圆弧。

独立目录生成候选板。重载并执行 `validate`、`connectivity`、`layout`，复核所有 DRC 定位与原理图一致性。两面各执行 `render`，实际查看铜层、丝印、阻焊开窗、极性、净空和过孔。对比 `compare` 与预期范围。参照 `examples/layout_climate.py` 的参数化局部改版。

生成制造资料使用 `manufacture <工程> <新目录>`。按原生引脚 1 标记核对贴片方向，检查钻孔、层数和阻焊。记录审查证据和实体工艺待办。

双层板优先用 `revise_board`。首次同步后按 `examples/indicator-board.json` 声明全部位号、板框圆角、网络、过孔、地铜和丝印。局部移动按 `examples/indicator-move.json` 声明相对位置。以板框中心线左上角为原点，向右、向下为正，单位为毫米。核对 `audit/revision` 中的差异、每次检查和最终双面图。失败现场位于源工程 `audit/failed-*`。

在 `pinmap.json` 中为供电脚填写 `bypass_pin` 和可选 `max_distance_mm`，按实际焊盘核对电源回路。`power_trunk` 表示整网为电源主干，同网含细支线时用 `power` 并逐段复核 `width_review`。图元分支点、圆弧和跨层回流仍需看图。

新建四层板时按 `examples/sampler-board.json` 在计划与机械契约中同时指定 `inner_planes`，按物理层序核对地和电源平面。以 `clearance_mm` 筛选避开异网的候选折点，先确认过孔再布线。保存后核对过孔网络、坐标、丝印避让、实际铺铜与内层导出。逐层查看 `front`、`inner1`、`inner2` 和 `back` 的电流回路及平面缺口。
