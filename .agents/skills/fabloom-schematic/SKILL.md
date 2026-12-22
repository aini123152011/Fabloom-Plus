---
name: fabloom-schematic
description: 用 Fabloom-Plus 在 KiCad 10 或嘉立创 EDA 专业版中创建分区清晰的可编辑原理图、校验器件与接线、执行版面分区核查或复核 ERC。
---

# 原理图设计与分区规范

绘制原理图前先加载 [分区与版式](references/zoning-and-layout.md) 和 [视觉复核](references/visual-review.md)。使用嘉立创 EDA 专业版时同时加载 [专业版操作](references/easyeda.md)。

发布或使用跨工程电路时读[模块发布与组合](references/modules.md)。用 `fabloom compose <组合计划> --project <工程> --output <新目录>` 展开固定版本的模块，核对 `assembly.json` 内的端口和布局要求。KiCad 与嘉立创专业版都可将原始组合计划直接交给 `draw` 核验原生文件。

**先划区再布图**：单页实体器件达到 10 个及以上时，必须用不重叠的虚线分区框或主分隔线划分功能模块，并在框左上角标注模块标题与关键电压/总线摘要；同时必须开启标准图框标题栏并填写与 `product.json` 一致的版本号、图名、日期、页码及绘制审核信息。单页超过 45 个实体器件时，优先按功能域拆分为多页原理图。模块内部就近直连，跨区信号再使用网络标签，禁止“刺猬标签图”和电容成排悬浮。

1. **工具与手册核验**：KiCad 工程先执行 `fabloom doctor --profile kicad`，嘉立创工程执行 `fabloom doctor --profile easyeda`。用 `fabloom-datasheet` 和 `fabloom-electrical` 核对原厂手册、[物理引脚](../fabloom-electrical/references/pinmux.md)、封装与最坏工况，写入 `contracts/constraints.json`。
2. **计划与模块组合（KiCad）**：新工程用 `fabloom init <目录>`。单页计划支持 `title_block`（标题栏图名、版本号、日期、作者/审核）、`zones`（虚线分区框，含 `name`、`title`、`subtitle`、`bounds`、`refs`）与 `dividers`（分隔线），自动校验分区不重叠与器件落框。复用模块用 `fabloom compose` 展开 `blocks` 与 `instances`，可在实例上设 `frame: true` 或 `title` 自动生成包裹虚线框。
3. **原生绘制与回读**：在官方编辑器中按分区绘制并保存。KiCad 用 `fabloom draw <目录> <计划.json> --source <原生目录>`（带 `--sync-board` 同步核验 PCB 焊盘）；嘉立创工程初始化加 `--eda easyeda`，保存后用 `fabloom easyeda-check` 或 `fabloom inspect` 回读。首次起草跨端契约和分区建议可运行 `fabloom draft-contracts <目录>`。
4. **版面门禁与视觉审计**：每次修改前先 `fabloom snapshot <目录>`，保存后依次运行 `fabloom erc <目录>`、`fabloom schematic-layout <目录>` 和 `fabloom render <目录> --side schematic --zones`（KiCad 按分区裁出高清局部图；嘉立创核对 `audit/schematic.png`）。逐区确认已开启标题栏且版本号与 `product.json` 一致、有虚线框与标题、电源向上、地向下、无孤线、无文字压线或重叠，修正后复查。
