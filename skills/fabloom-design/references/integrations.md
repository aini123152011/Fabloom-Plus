# 官方工具与验证范围

只在任务需要时提示用户从官网下载工具。已有工程归档和报价可以在本地复核。

| 工具 | 使用范围 | 复核步骤 |
|---|---|---|
| [KiCad 10](https://www.kicad.org/download/) | 官方编辑器绘图，`kicad-cli` 回读、检查和导图，官方 `pcbnew` 修订 PCB | 执行 `fabloom doctor --profile kicad`。缺少命令时提示用户安装官方发行版并配置 PATH 或 `KICAD_CLI` |
| [嘉立创 EDA 专业版](https://pro.lceda.cn/) | 官方编辑器改版、原生检查和导出 | 需要官方 CLI 时执行 `fabloom doctor --profile easyeda`。命令缺失时提示用户安装并配置 `lceda-pro`，已安装但未连接时提示启动编辑器。使用导出的 `.enet` 和 `.epro2` 复核 |
| [嘉立创开放平台](https://open.jlc.com/develop-guide) | 立创商城分仓和阶梯价、SMT 贴片库、PCB 计价 | 用 `fabloom refresh-prices <工程> --online --provider lcsc` 核对商城，代贴改用 `jlc-smt`。裸板用 `fabloom pcb-price <工艺文件>`。本地报价用 `--quotes <报价>` 导入 |

用独立副本复核保存、重载和检查结果。将发现及适用版本记录到产品 `audit/`。
