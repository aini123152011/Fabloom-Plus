---
name: fabloom-sourcing
description: 为 Fabloom 产品核验手册、封装、基础库库存和不同批量下的物料性价比。
---

# 采购与替代料

对已登记手册的器件，使用 `fabloom-datasheet` 为候选准备 `document` 和 `citations.pinout`、`citations.electrical`，绑定候选型号和被替换位号。按基准证据编号填写 `parameters`，逐条确认候选原文、表头、限定值和工况。核对 `technical` 的计算结果和缺口。`scores` 是合格方案的相对成本分，最低整批价为 100 分。

安装工作区中的 `examples/` 路径从 `.fabloom/examples/` 查找，报价与库存按实际采购日期核对。

从需求提取电压、电流、精度、温度范围、封装、引脚和供货约束。逐项引用原厂手册章节或官方库。相同型号的不同厂商分别核对。引脚不兼容时按电路改版评估。

原理图写入 `Manufacturer`、`MPN`、`LCSC`。用 `refresh-prices <工程> <新报价>` 采集库存和目录单价，用 `cost <工程> --quantity 5` 检查实际位号。定价依据、币种、日期、阶梯起点、起订量、包装倍数和上料费记录在 `sourcing.json`。同料合并后取整，按整批件数选档。`--setup` 用于明确指定的扩展料费假设。

至少比较样板和量产批量，先排除短缺、额定值不足和手册待核验的方案。向使用者报告已知小计及缺项，标出造成成本变化的主要器件。替代后重新检查图纸、封装、热预算和可制造性。

使用 `compare_parts` 比较同一时间和币种的备选报价。备选料的 `refs` 留空，`replaces` 引用现用料号，核验 `footprint`、`pinout` 和 `electrical` 后再写 `verified`。工艺或电气差异写入 `restrictions`。按 `loss_percent` 备料、MOQ 和包装取整，核对 `ranking` 和 `batch_saving`。候选结果只做推演，采用后须刷新实际工程和采购清单。

跨供应商时为每个候选明确 `offer.supplier`，用 `supplier_fees` 逐家填写同一币种的整单费用。`combine=true` 按被替换编号互斥，在 256 种以内枚举组合。核对 `known_total`、`missing` 和库存缺口，确认合并订单后的数量档位。`examples/sampler/alternatives-scenario.json` 的第二供应商为演算数据，决策时使用可追溯的实际报价。
