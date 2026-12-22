# 电路模块的发布和复用

先用 `fabloom module list <工程> --query <用途或料号> --details` 读端口、布局、原理图计划和原始清单。版本号必须精确到三段。出现在 `native_checked` 记录中的原生证据覆盖来源器件、引脚连接和 ERC。跨项目复用时按目标板的供电、封装、净空、图面与实测条件重新核对。遇到 `stale`，检查来源工程和原生报告，再以新版本发布。

## 发布来源电路

1. 在来源工程内准备模块的单页计划。保留与原生文件相同的实体位号、脚号和网名。采购属性使用 `Manufacturer`、`MPN` 和 `LCSC`。报价文件沿用工程的 `sourcing.json`，发布时按位号截取，采集时间带时区。用模块定义的 `catalog` 字段可改选另一份工程内清单。
2. 为每个跨边界网络声明 `ports`。模块片段允许端口只有一个实体脚，整页组合后每网至少两个实体脚。电源使用 `power`，中性参考地用 `ground` 和 `passive`，信号使用精确类型，例如 `i2c-sda` 与 `i2c-scl`。方向选 `in`、`out` 或 `io`。同网的驱动电压范围须全部落在接收端允许范围内。双向口采用相同的约定工作电压窗口，开漏总线还要人工核对上拉和地址。
3. 电源输出的 `peak_ma` 表示供电能力，输入的 `peak_ma` 和 `average_ma` 表示最坏工况和平均用量。为稳压模块填入带下游负载和转换损耗的输入电流。组合时逐网累加，整板需求从单路外部输入取得。多个外部电源分别核算并列为待核项。
4. 在来源工程保存并回读原生文件。专业版还要准备独立清单、ENET、原生文档和匹配的 `audit/easyeda.json`。运行 `fabloom module publish <来源工程> <定义.json> --workspace <工作区>`。首次可指定上级工作区，后续默认向上查找最近的安装清单、经验库或模块库。只有计划和采购资料时加 `--reference`，组合报告会列出人工复核项。

## 离线演练

以下 PowerShell 示例在系统临时目录创建两个独立工程。测试器件、报价和工况均为示例数据，仅用于核对软件流程。运行时从 Fabloom-Plus 源码根目录启动。

```powershell
$lab = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
$src = Join-Path $lab 'source'
$dst = Join-Path $lab 'target'
uv run fabloom init $src
uv run fabloom init $dst
@'
{
  "parts": [
    {"reference":"P1","symbol":"Test:Pin","value":"Pin","at":[30,40],"properties":{"Manufacturer":"Fixture","MPN":"PIN","LCSC":"DEMO"}},
    {"reference":"P2","symbol":"Test:Pin","value":"Pin","at":[60,40],"properties":{"Manufacturer":"Fixture","MPN":"PIN","LCSC":"DEMO"}}
  ],
  "wires":[["P1.1","P2.1"]], "labels":{"VIN":[30,40]}, "nets":{"/VIN":["P1.1","P2.1"]}
}
'@ | Set-Content -Encoding utf8 (Join-Path $src 'drawing.json')
@'
{
  "captured":"2026-01-01T00:00:00+08:00", "currency":"CNY", "assumptions":"离线演练",
  "offers":{"DEMO":{"manufacturer":"Fixture","mpn":"PIN","refs":["P1","P2"],"stock":100,
    "tiers":{"1":"0.20","20":"0.10"},"setup":"2","source":"模拟报价","verified":true}}
}
'@ | Set-Content -Encoding utf8 (Join-Path $src 'sourcing.json')
@'
{
  "key":"load@1.0.0", "title":"测试负载", "tags":["power"], "drawing":"drawing.json",
  "width_mm":8, "height_mm":6, "layout":["预留板边间距"],
  "ports":{"/VIN":{"kind":"power","direction":"in","voltage_v":[3,3.6],"peak_ma":60,"average_ma":20}}
}
'@ | Set-Content -Encoding utf8 (Join-Path $src 'module.json')
uv run fabloom module publish $src (Join-Path $src 'module.json') --workspace $lab --reference
uv run fabloom module list $dst --query power
$plan = Join-Path $dst 'assembly.json'
@'
{
  "modules":{"load":"load@1.0.0"}, "external":["/VIN"],
  "instances":[
    {"block":"load","refs":{"P1":"P1","P2":"P2"},"nets":{"/VIN":"/VIN"}},
    {"block":"load","refs":{"P1":"P3","P2":"P4"},"nets":{"/VIN":"/VIN"},"offset":[0,30]}
  ]
}
'@ | Set-Content -Encoding utf8 $plan
uv run fabloom compose $plan --project $dst --quantity 5 --output (Join-Path $dst 'bundle')
```

预期峰值 120 mA，平均 40 mA，占板估计 16 × 6 mm。5 块板采购 20 件，材料 2 元，同料号上料费 2 元，合计 4 元。所有模块默认排在同一行，实例的 `row` 可分行。每行宽度相加取最大行宽，各行高度取最大值再相加。模块宽高应包含布线和净空余量，图纸坐标 `offset` 仅用于原理图。

## 交给目标工程

- 在探索路线中填写 `"assembly":"assembly.json"`，路径相对于产品根目录。用 `feasibility` 比较预算、电流和尺寸，正式物料优先用 `--online` 询价。
- 组合时将板外接口写入 `external`。为所有实例提供完整位号、网络映射，复用同一模块时给内部网络独立的局部标签。专业版在组合计划顶层加 `"easyeda":{"project":"目标工程名","document":"原生图页编号"}`，需要校验 PCB 时再填 `board`。专业版逐脚清单自动去掉局部网名前导斜杠并检查网名冲突。
- 用 `compose --output` 生成的 `drawing.json` 指导绘图，核对 `assembly.json` 中的布局要求和证据。把核准的 `sourcing.json` 用作目标产品清单，专业版把核准的 `easyeda.json` 放到 `contracts/`。输出目录里的 `assembly.json` 是核算报告，原始组合计划保存在其 `plan` 字段。
- 在官方编辑器绘图、保存和重载。对原始组合计划运行 `fabloom draw <工程> <组合计划> --source <原生目录>`，随后复查目标工程的原生 ERC、适用的 DRC、图面和采购成本。
