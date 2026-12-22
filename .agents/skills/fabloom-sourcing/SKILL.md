---
name: fabloom-sourcing
description: 为 Fabloom 产品核验手册、封装、基础库库存和不同批量下的物料性价比。
---

# 采购与替代料

采购自检出现超支或缺货时，修正前用 `fabloom lesson capture <工程> --stage sourcing --quantity <板数> --scope <范围>` 固定报价和预算。换料前保存原生快照，换料后用 `impact --snapshot` 查看 `links.replacements`，再用 `fabloom lesson capture <工程> --snapshot <快照编号> --ref <位号> --quantity <板数>` 记录。核实新料、连通性和报价后按 `fabloom-review` 复验并提炼建议。

对已登记手册的器件，使用 `fabloom-datasheet` 为候选准备 `document` 和 `citations.pinout`、`citations.electrical`，绑定候选型号和被替换位号。按基准证据编号填写 `parameters`，逐条确认候选原文、表头、限定值和工况。核对 `technical` 的计算结果和缺口。`scores` 是合格方案的相对成本分，最低整批价为 100 分。

从需求提取电压、电流、精度、温度范围、封装、引脚和供货约束。逐项引用原厂手册章节或官方库。相同型号的不同厂商分别核对。引脚不兼容时按电路改版评估。

原理图写入 `Manufacturer`、`MPN`、`LCSC`。国内询价优先使用嘉立创开放平台。单料用 `fabloom price C17414 --region cn`，整表用 `fabloom refresh-prices <工程> --online`，自购选 `--provider lcsc`，代贴选 `--provider jlc-smt`。按需使用 `--cache <目录>` 复用同一批报价，`--max-age-minutes 0` 强制联网。核查 `captured`、`provider`、`traces`、`original_tiers`、`tiers` 和 `warehouses`，分仓数量缺失时库存合计待询。

通过环境变量 `JLC_OPENAPI_APP_ID`、`JLC_OPENAPI_ACCESS_KEY`、`JLC_OPENAPI_SECRET_KEY` 或用户目录的 `.jlc-openapi-config.json` 读取应用授权。手工询价按 `sourcing.json` 整理后用 `fabloom refresh-prices <工程> --quotes <报价>` 导入。用 `fabloom cost <工程> --catalog <新快照>` 检查位号、型号、批量和库存。核对起订量、包装倍数、贴装库别和上料费，沿用工程已确认条件。扩展料费假设用 `--setup` 明示。正式制造使用工程内已确认的 `sourcing.json`。

在 `contracts/cost.json` 中用 `currency`、`bom_per_board`、`self_assembly` 和 `loss_percent` 声明币种、单板实装物料上限、自焊与备料比例。按板数填写 `batches`，例 `{"5":{"limit":"300","extras":{"pcb":"30","shipping":null}}}`。裸板、加工、外设、运费等整批费用各计一次，待询填 `null`。与供应商整单费用和上料费核对，避免重复计费。

用 `fabloom cost <工程> --quantity 5 --also 100` 对比实际样板和量产批量。按需用 `--self-assembly` 试算自焊，`--bom-budget` 试算单板上限。按 `drivers` 优先排查成本占比高的器件，分别报告实装、备料、包装余料、已知支出和缺口。标明报价时间和档位，仅有一个价格档时说明批量估算依据。

用 `fabloom optimize-cost <工程> --target 35 --online` 检查单板差额和各档整批净节省。`--discover` 对前五种重点器件用型号搜索商城，结果须人工核验。用 `--alternatives <备选清单>` 同批刷新和复算组合，或用 `fabloom compare-parts` 比较同时间、同渠道和同币种的已采集报价。备选料的 `refs` 留空，`replaces` 引用现用料号，核验 `footprint`、`pinout` 和 `electrical` 后再写 `verified`。工艺或电气差异写入 `restrictions`。按 `--loss-percent` 备料、MOQ 和包装取整，核对库存、`budget`、`ranking_basis` 和 `batch_saving`。采用候选后刷新原生工程和采购清单，复查图纸、封装、热预算和可制造性。

用 `mode` 或 `--mode` 选择 `economy` 最低整批价、`balanced` 兼顾库存和贴装、`performance` 优先已核验的最小供电裕量。缺少可比工况时按 `manual_review` 处理。用 `fabloom pcb-price <工艺文件>` 核对裸板工艺，`cost --pcb-spec <工艺文件>` 按匹配板数试算一次支付总额。用 `cost <工程> --previous <旧工程>` 核对改版差额和变动原因。

跨供应商时为每个候选明确 `offer.supplier`，用 `supplier_fees` 逐家填写同一币种的整单费用。`combine=true` 按被替换编号互斥，在 256 种以内枚举组合。核对 `known_total`、`missing` 和库存缺口，确认合并订单后的数量档位。按采购日期核对报价来源和库存。
