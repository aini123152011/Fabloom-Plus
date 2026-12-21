# 嘉立创 EDA 专业版原理图规范

1. **初始化与清单**：新工程执行 `fabloom init <目录> --eda easyeda`。在 `contracts/easyeda.json` 登记 `project`、`document`（单页）或 `documents`（多页原理图编号数组）、`board`、器件料号与预期引脚映射。可先在官方编辑器保存后运行 `fabloom draft-contracts <目录>` 生成契约与分区建议草案。
2. **开启标题栏与绘制虚线分区框**：
   - 图框属性保持 `Title Block = 1`（开启显示），如实填写 `Name`、`Version`（与 `product.json` 的 `version` 对齐，勿保留默认 `V1.0`）、`Company`、`Drawed`、`Reviewed` 与 `Part Number`，确保右下角清晰展示版本、日期和页码。
   - 使用「放置 → 图形 → 矩形（RECT）」或「折线（POLY）」圈定每个功能模块，线型设为**虚线**，颜色选用低饱和度浅灰/浅蓝，避免与电气导线混淆。
   - 图形分隔线使用普通图形线段（不归属电气导线 `WIRE`），长度覆盖对应分栏。
   - 标题使用 `TEXT` 放置于分区框内顶部或框顶上方，字号统一（如总标题 16~18 pt，分区标题 11~13 pt，电参说明 9~10 pt）。
3. **保存、导出与本地复核**：
   - 在官方编辑器保存并重载，导出 ENET 2.0 网表至 `hardware/<产品名>.enet`，导出原生检查结果（ERC、详细 DRC 与飞线状态）及文件指纹至 `audit/easyeda.json`，导出高清原理图至 `audit/schematic.png`。
   - 依次执行 `fabloom erc <目录>`、`fabloom schematic-layout <目录>`、`fabloom connectivity <目录>` 与 `fabloom layout <目录>`，并打开 `audit/schematic.png` 逐区核对图面。
