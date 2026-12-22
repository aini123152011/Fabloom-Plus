---
name: fabloom-review
description: 复核 Fabloom 工程改版差异、原生检查、图面与制造包，归档样板实测、复测和修正依据。
---

# 工程复核

本次限定模块时，在 `context`、`impact`、`stage-check` 中沿用 `--only`，例如 `--only hardware`。按 `reviews` 中的命令复查，将 `deferred` 留在交接记录。局部任务用对应阶段结论交付。整机验收时用 `fabloom modules list <工程>` 核对长期范围，再执行 `assess`，通用判据和各启用模块的专属判据均须满足。

按当前任务执行 `fabloom context <工程> --task <编号>`，或用 `--stage review` 加载审查依据。读取 `fabloom inspect` 的原生回读。修改前运行 `fabloom snapshot <目录>`，保存返回的标识。保存后运行 `fabloom impact <工程> --snapshot <快照编号>`，有交接任务时追加 `--task <编号>`。按 `reviews` 核对受影响的模块和契约，用 `fabloom compare <工程> <快照编号>` 逐项查看前后值。文件摘要变化时也要检查图形、文字和项目设置。

运行 `fabloom stage-check <工程> --stage review` 汇总契约、原生检查、连通性和当前图面。局部工作可选 `schematic` 或 `pcb`。查看 `checks` 原始报告和 `next_steps`，整图有效时仍须人工看图。按需单独运行 `fabloom validate`、`fabloom erc <目录>`、`fabloom schematic-layout <目录>`、`fabloom connectivity` 和 `fabloom layout`。逐项检查分区框与分隔线、未连接、净距、原理图一致性和晶振过孔，`missing` 时补足证据。`fabloom render` 支持 schematic（KiCad 可加 `--zones` 按分区自动裁图，嘉立创列出分区）、front、back、inner1 和 inner2，局部区域参数依次为图幅左、上、宽、高，单位毫米。检查器件间距、文字、丝印、焊盘与过孔，记录人工复核结果。

工程定义 `contracts/constraints.json` 时运行 `fabloom constraints`，按证据编号核对手册、输入预算和实际余量。逐项检查未覆盖的引脚、板级模型及待实测工况。换版后重新生成制造包并复核签认指纹。

KiCad 渲染自动登记图面。核对手工导出的 `audit/<图面>.png` 来自当前设计后，运行 `fabloom render <目录> --side <图面> --confirm-export`。阅读报告中的 `visual_warnings`，重新导出过期图面。

嘉立创工程在官方编辑器内保存、重载并导出 ENET 2.0 及归档。运行 `fabloom easyeda-check <清单> --netlist <制造网表.enet> --archive <工程.epro2>`，用 `project_uuid` 核对网表来源和原生警告。涉及板面修改时按 [PCB 改版](../fabloom-pcb/SKILL.md)复核候选归档和过孔记录。

## 制造与验收

制造前按[采购与替代料](../fabloom-sourcing/SKILL.md)复核正式报价、预算、加工和运费，按实际板数执行 `fabloom cost <工程> --quantity <板数>`。报价或目标变动后重新导出制造包，保留原始报价和复核记录。

用 `fabloom stencil <产品目录> <Gerber 压缩包>` 对照机械契约检查局部钢网。交付前运行 `fabloom verify-release <产品目录> <制造包目录>`，核对指纹、钻孔、钢网、BOM、贴片坐标及采购缺项。自动复验结果见 `data_status`，嘉立创钢网和贴装方向需单独签认。保留原始报价与手工复核记录。

用 `fabloom report <工程> <新文件.html>` 导出当前版本的离线报告。核对版本指纹、各阶段结论和实测判据。制造包通过复验后，联动位号与板面核对装配，底面按镜像查看。页面勾选仅供本次核对，样板结论由 `fabloom record-trial` 归档。

运行 `fabloom assess`，在 `checks.schematic_layout` 中逐页核对版面问题。修正 `fail` 并补齐 `missing`，在当前版本实测记录中签认人工待核项，复验时用 `reviewed_checks` 确认签认范围。用 `fabloom prepare-trial` 在独立目录创建版本绑定的 `trial.json`、`criteria.json` 和附件目录。按各项判据采集实物数据。用 `fabloom record-trial` 封存测量时间、批号、样品、仪器条件、实测值、人工复核结论和原始附件。复测引用同一批次、同一样品最新的 `previous` 并填写 `correction`。`stale` 中的旧记录供追溯，当前版本以新测量结果为准。

## 问题复盘

查看阶段自检的 `advice` 和 `lesson_refs`，按当前设计核对人工建议。对可复用的失败，在修正前从 `lesson_candidates` 选取子项，用 `fabloom lesson capture <工程> --stage pcb --check layout.drc --scope <范围>` 采集，按实际阶段和子项调整。样板越界时用 `fabloom lesson capture <工程> --trial <失败记录编号>`，后续按同一样品复测。

修正后用 `fabloom lesson verify <工程> <复盘编号> --cause "<查明的根因>" --fix "<实际修正>"` 复验。通过后将有明确适用条件的建议用 `fabloom lesson promote <工程> <复盘编号> --advice "<适用条件与核对动作>"` 发布到当前工作区。需要撤回时用 `fabloom lesson retire <工作区> <复盘编号>`。单项复验通过后继续完成阶段检查与人工审图。

同一根因连续修正两轮仍存在时保留现场，报告原始证据、尝试和所需决定。交付说明要包含当前验证范围和剩余问题。
