---
name: fabloom-datasheet
description: 在 Fabloom 工程中查找芯片原厂手册、检索 PDF 引脚表和参数，绑定型号、修订版、物理页及引用证据。
---

# 原厂手册与证据

定位表格后用 `extract_datasheet` 或 `fabloom extract-datasheet <工程> U2 11,21` 提取草案。检查 `parameters` 的原始单位和限定列，对照 `draft.citations` 中的表头、原行和页码。`draft.electrical.pinmux` 只列出手册与实际符号能对应的方向和 GPIO。逐条确认外设复用、限定工况和封装，再合入目标契约，保留其他位号已有约束。

用 `inspect_design` 核对 `manufacturer`、`mpn`、封装和物理引脚。到厂商产品页查找对应订货后缀、温度等级和封装，确认版号。用 `fabloom fetch-datasheet <工程> <原厂HTTPS直链> <新文件名.pdf>` 下载或使用工程 `datasheets/` 内的原件。换版时保留旧文件。

调用 `search_datasheets` 或 `fabloom datasheet <工程> <关键词> --filename <文件名.pdf> --page <物理页>`。省略页码可搜索全文。对照 PDF 原图核对表头、脚注、单位、最小值、典型值、最大值与测试条件。扫描页和表格错行保留人工核对项。

参考 `.fabloom/examples/constraints/contracts/constraints.json`，源码工作区使用 `examples/constraints/`。在产品 `contracts/constraints.json` 的 `documents` 登记位号、型号、来源、摘要、版本原文和版本页。在 `citations` 登记参数编号、位号、物理页、章节、适用工况、原文。经人工核验后填写 `reviewed`。引用失效时重新核对受影响的全部判据。

交给 `fabloom-pinmux`、`fabloom-electrical` 和 `fabloom-emc` 使用同一组证据编号。执行 `check_constraints`，报告缺件、错版及需要实测的条件。
