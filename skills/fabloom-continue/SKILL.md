---
name: fabloom-continue
description: 在 Fabloom-Plus 产品工程中接续上次工作、处理中断交接、核对手工改动和过期证据，定位下一项可执行任务。
---

# 继续产品工程

在产品目录运行 `fabloom continue`，从工作区运行时追加产品路径。用户指定任务时加 `--task <编号>`，本次只做硬件时加 `--only hardware`。按返回的 `context_command` 读取本轮上下文，后续 `context`、`impact` 和 `stage-check` 沿用同一 `--only`。仅加载当前阶段 `skills`，将 `impact.deferred` 记录为后续复查事项。

核对 `lessons` 中与本轮任务有关的 `open` 和 `stale` 记录。运行 `fabloom lesson list <工程> --details` 查看原检查、失败证据和最近的修正。若 `lesson_warnings` 提示档案损坏，先核实来源。恢复后按原判据复验，交接时记录复盘编号。

核对 `dependencies`、阶段、范围和下一步。按 `excerpts` 定位任务正文，必要时从 `documents` 读取完整资料。多个方向并行时用 `fabloom task list <工程>` 核对依赖。旧工程可直接沿用 `pending` 和已有规格、决策。

先核对 `changes` 中新增、修改和删除的内容。已有原生工程用 `inspect` 或 `easyeda-check` 回读，在 `impact.reviews` 中逐项核对变更依据和复查命令。已有原生快照时给 `continue` 加 `--snapshot <编号>` 追踪位号、网络、机械锚点和料号，用 `compare` 查前后值。需要复核 ERC、DRC 时执行 `continue <工程> --check`，逐项读取 `checks`。查看 `trials.current`、`trials.stale` 后按需用 `assess` 判断实测结论。发生冲突时保留用户改动，定位受影响的接口与判断依据后再继续。

`waiting_for` 列出待解决的前置任务，`stale_evidence` 列出丢失或变化的证据。先补证或重验，确认后通过重复的 `--evidence <工程相对路径>` 登记整组文件。恢复探索任务时用 [fabloom-brainstorm](../fabloom-brainstorm/SKILL.md) 复算当前方案。其余任务按 [fabloom-design](../fabloom-design/SKILL.md) 的专业入口继续。原生改版前保存快照。

先执行 `fabloom stage-check <工程> --task <编号>`，查清 `next_steps` 中的待处理项，记录人工复核情况。完成本轮核对后执行 `fabloom task update <工程> <编号> --status in_progress --note "<查证结果>" --next-step "<下一步>"`。每次更新都会记录新的磁盘基线。阻塞时用 `blocked` 和解除条件，完成时用 `done`、验证结论和证据。会话交接以产品任务和工程资料为准。
