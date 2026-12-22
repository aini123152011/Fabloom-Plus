---
name: fabloom-pcb
description: 在 Fabloom 中布局、布线、铺铜、调整丝印和改版，检查双层或四层 PCB 的 EMC、ESD、参考面和 SI/PI 预算。
---

# 布局与生产

已同步的空板可在 `place` 内按位号指定 `alternatives`。连同原位最多 256 种组合。先确认板框、固定锚点、相对定位和 `traces`，再比较 `optimization` 的估算长度及入选位置。按原生 DRC、器件外框、去耦距离与实际走线复核候选。

按任务加载 [布局](references/placement.md)、[走线](references/routing.md)、[电源与回流](references/power.md)、[晶振](references/crystal.md)、[丝印](references/silkscreen.md) 和 [视觉复核](references/visual-review.md)。单独改丝印时只读后两份。已安装的工程经验位于工作区 `.fabloom/knowledge/lessons/`，源码工作区使用 `knowledge/lessons/`。

电源载流与压降按[电源与回流](references/power.md)核算。处理 `emc`、`routing` 阶段或复核跨层回流、敏感线、保护器件及 SI/PI 时，读[回流、干扰与保护](references/emc.md)。

运行 `snapshot`，固定板框、孔位、板边接口与天线净空。预留器件外框和返修空间，按信号流布置主芯片和外围，最近的去耦电容距电源脚控制在 2 至 3 mm 以内。核对 ESD 回路和晶振下方铜皮。常规信号 6 至 8 mil，主电源 20 至 40 mil，过渡用 45 度或圆弧。

独立目录生成候选板。重载并执行 `validate`、`connectivity`、`layout`，复核所有 DRC 定位与原理图一致性。两面各执行 `render`，实际查看铜层、丝印、阻焊开窗、极性、净空和过孔。对比 `compare` 与预期范围。

生成制造资料使用 `manufacture <工程> <新目录>`。按原生引脚 1 标记核对贴片方向，检查钻孔、层数和阻焊。记录审查证据和实体工艺待办。

KiCad 双层板使用 `fabloom revise-board` 生成独立候选。首次同步后在布局计划中声明全部位号、板框圆角、网络、过孔、地铜和丝印。局部移动用 `relative_to` 声明相对位置。以板框中心线左上角为原点，向右、向下为正，单位为毫米。核对 `audit/revision` 中的差异、每次检查和最终双面图。失败现场位于源工程 `audit/failed-*`。

嘉立创专业版在官方编辑器内另存候选，重新铺铜、保存、重载并导出。运行 `fabloom revise-easyeda <清单> <基线归档> <改版计划> <证据目录> --candidate <候选归档>`，可加 `--layers <Gerber 压缩包>` 渲染双面图。核对原生 DRC、原理图和板面。`inspect` 将可量测的直线、两点圆弧和过孔统一为毫米，按 `LAYER_PHYS.zIndex` 核对层序。

专业版增加过孔时在改版计划中指定基线指纹、网络和以 mil 为单位的坐标、钻孔直径及外径。纵轴向上。核对 `vias-before.json` 与 `vias-after.json` 的原生精度、编号和位置，检查 `pour-rebuild.json` 中重铺铜区数量。

在 `pinmap.json` 中为供电脚填写 `bypass_pin` 和可选 `max_distance_mm`，按实际焊盘核对电源回路。`power_trunk` 表示整网为电源主干，同网含细支线时用 `power` 并逐段复核 `width_review`。图元分支点、圆弧和跨层回流仍需看图。

新建四层板时在计划与机械契约中同时指定 `inner_planes`，按物理层序核对地和电源平面。内二层需要分区时，在机械契约的 `power_partitions` 中列出额外网名，在布局计划的同名字段中按网名给出相对板框左上角的毫米制多边形顶点。各分区互不重叠，主电源自动退让。以 `clearance_mm` 筛选避开异网的候选折点，先确认过孔再布线。保存后核对过孔网络、坐标、丝印避让、实际铺铜与内层导出。逐层查看 `front`、`inner1`、`inner2` 和 `back` 的电流回路及平面缺口。
