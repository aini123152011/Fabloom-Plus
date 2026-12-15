# 外部能力与验证范围

| 接入 | 使用范围 | 可追溯版本和复核方法 |
|---|---|---|
| KiCad CLI、KiCad MCP、pcbnew | 保存回读、绘图与板图修订 | Climate 和采样板记录为 KiCad 10.0.8。运行 `fabloom doctor` 核对本机 CLI 及 MCP 工具列表 |
| 嘉立创专业版、easyeda-agent | 归档导入、图元、过孔和图面复查 | Climate Rev B 记录为专业版 4.1.128 与 easyeda-agent 1.25.2。先核对 `easyeda health` 的目标窗口 |
| JLCPCB MCP | 目录、库存和参考价 | 按 `component_search` 返回的厂商、订货型号和供货编号核验，报价的 `captured` 记录查询时点 |
| kicad-happy、pcb-layout-design、datasheets、emc、spice | 适用时补充专业审查和模型判断 | 外部技能版本随宿主安装，使用时记录加载路径、实际版本和验证工程。缺少外部技能时使用 Fabloom 对应专项流程 |

版本变更后用独立副本复核保存、重载和检查能力。将发现及适用版本记录到产品 `audit/`。
