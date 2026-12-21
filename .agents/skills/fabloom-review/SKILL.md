---
name: fabloom-review
description: 审查 Fabloom 工程的契约、网表、PCB 焊盘映射、DRC 和图面，或依据快照复核局部改版的影响范围。
---

# 原生复核

用 `fabloom report <工程> <新文件.html>` 导出当前版本的离线报告。核对版本指纹、各阶段结论和实测判据。制造包通过复验后，联动位号与板面核对装配，底面按镜像查看。页面勾选仅供本次核对，样板结论由 `fabloom record-trial` 归档。

工程定义 `contracts/constraints.json` 时运行 `fabloom constraints`，按证据编号核对手册、输入预算和实际余量。逐项检查未覆盖的引脚、板级模型及待实测工况。换版后重新生成制造包并复核签认指纹。

读取 `fabloom context`、`fabloom inspect` 和 `fabloom rules`。修改前运行 `fabloom snapshot <目录>`，保存返回的标识。修改后重新读取工程，调用 `fabloom compare` 比较位号、引脚、封装位置、走线和文件摘要。文件摘要变化时也要检查图形、文字和项目设置。

按工程范围运行 `fabloom validate`、`fabloom erc <目录>`、`fabloom schematic-layout <目录>`、`fabloom connectivity` 和 `fabloom layout`。逐项检查分区框与分隔线、未连接、净距、原理图一致性和晶振过孔，`missing` 时补足证据。`fabloom render` 支持 schematic（可加 `--zones` 按原理图分区自动裁出高清局部图）、front、back、inner1 和 inner2，局部区域参数依次为图幅左、上、宽、高，单位毫米。检查器件间距、文字、丝印、焊盘与过孔，记录人工复核结果。

嘉立创工程在官方编辑器内保存、重载并导出 ENET 2.0 及归档。运行 `fabloom easyeda-check <清单> --netlist <制造网表.enet> --archive <工程.epro2>`，用 `project_uuid` 核对网表来源，逐项核对原生警告。用 `fabloom stencil <产品目录> <Gerber 压缩包>` 对照机械契约检查局部钢网。交付前运行 `fabloom verify-release <产品目录> <制造包目录>`，核对指纹、钻孔、钢网、BOM、贴片坐标及采购缺项。保留原始报价与手工复核记录。

同一根因连续修正两轮仍存在时保留现场，报告原始证据、尝试和所需决定。交付说明要包含当前验证范围和剩余问题。

嘉立创工程改版先在官方编辑器另存独立副本，修改文字、丝印和过孔后重铺铜，保存重载并导出归档。运行 `fabloom revise-easyeda <清单> <基线归档> <改版计划> <证据目录> --candidate <候选归档>`，可加 `--layers <Gerber 压缩包>` 渲染双面图。复核原生 DRC、原理图和板面后记录结论。

专业版增加过孔时在改版计划中指定基线指纹、网络和以 mil 为单位的坐标、钻孔直径及外径。纵轴向上。核对 `vias-before.json` 与 `vias-after.json` 的原生精度、编号和位置，检查 `pour-rebuild.json` 中重铺铜区数量。

运行 `fabloom assess`，在 `checks.schematic_layout` 中逐页核对版面问题。修正 `fail` 并补齐 `missing`，在当前版本实测记录中签认人工待核项，复验时用 `reviewed_checks` 确认签认范围。用 `fabloom prepare-trial` 在独立目录创建版本绑定的 `trial.json`、`criteria.json` 和附件目录。按各项判据采集实物数据。用 `fabloom record-trial` 封存测量时间、批号、样品、仪器条件、实测值、人工复核结论和原始附件。复测引用同一批次、同一样品最新的 `previous` 并填写 `correction`。`stale` 中的旧记录供追溯，当前版本以新测量结果为准。
