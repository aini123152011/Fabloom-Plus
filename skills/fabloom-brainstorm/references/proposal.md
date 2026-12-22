# 方案输入

探索任务中的 `proposal.json` 可以逐项补齐。下例是临时估算，用于演示字段。

```json
{
  "must_have": ["本地显示"],
  "acceptance": ["5 V 输入时，每 10 秒刷新一次显示，连续运行 24 小时"],
  "questions": [],
  "quantity": 5,
  "limits": {"supply_v": 5, "peak_ma": 300, "power_mw": 500, "width_mm": 45, "height_mm": 30},
  "routes": {
    "wired": {
      "solution": "有线供电和本地显示",
      "tradeoff": "功耗较低，数据只在本地查看",
      "features": ["本地显示"],
      "demand": {"input_v": [4.75, 5.25], "peak_ma": 120, "average_ma": 55, "width_mm": 40, "height_mm": 28},
      "bom_per_board": "28",
      "risks": ["核实显示屏排线的弯折空间"]
    }
  }
}
```

- `features` 逐字对应 `must_have`。省略表示覆盖情况待查，显式空列表表示缺少全部必需功能。电流均按同一输入端计算，平均功耗为标称伏数乘平均毫安数。板框上限取方案和机械契约中较小值。
- 成本条件使用 `contracts/cost.json`，例 `{"currency":"CNY","bom_per_board":"35","self_assembly":true}`。只有手工估值时记录单板装用金额。准备报价后将路线的 `bom_per_board` 换成 `"catalog":"tasks/idea/research/wired.json"`，路径相对于产品根目录。文件沿用 `sourcing.json` 格式，每条路线列出预期位号，可复用同一份清单。选定后使用原生网表和 `fabloom cost` 复核。
- `--online` 按本轮全部料号查询，商城自购默认 `lcsc`，代贴用 `--provider jlc-smt`。核对 `captured`、`traces`、库存、备料和费用。按目标板数调整 `quantity` 分别复算样板和量产。
- 模块路线可写 `{"solution":"复用两组采样电路","features":["采样"],"assembly":"tasks/idea/assembly.json"}`。此时省略 `demand`、`catalog` 和 `bom_per_board`，由模块推导。检查 `assembly.interfaces`、`assembly.sources`、`assembly.manual_review` 和 `cost`。用 `--online` 合并各路线料号后向嘉立创国内接口询价。
- `selected` 填路线键，`reason` 写选择依据。硬冲突优先于缺项，风险项需人工复核。检查 `routes` 下各自的 `issues` 和 `missing`。把待用户决定的问题按影响程度写入 `questions`，`next_question` 返回首项。
