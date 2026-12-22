# 回流、干扰与保护

读取 `fabloom inspect` 的板层、焊盘、过孔和走线，先在原生编辑器中重铺铜并保存。按实际叠层在 `contracts/constraints.json` 的 `routing` 中定义 `returns` 的 `net`、`layer`、`plane`、`reference` 和 `evidence`。每段走线选相邻的连续参考面。

用 `separation` 指定敏感网、干扰网和最小铜边间距。用 `placement` 声明接口与保护件、晶振与芯片或敏感器件与干扰源的焊盘对。用 `signals` 和 `pdn` 初估阻抗、时延、等长、目标阻抗和阶跃压降。对照板厂叠层及工艺容差复算。

运行 `fabloom constraints <工程> --scope routing` 和 `fabloom layout <工程>`，根据 `gaps` 坐标逐层 `render` 查看。核对跨层回流、缝合过孔、并行耦合长度、ESD 电流是否先经过保护件、接地回路、晶振下方禁铜和敏感区域净空。保留波形、场求解和样板 EMC 实测待办。

嘉立创专业版按 `POURED.pourFill` 核对实填直线轮廓、无圆角矩形和孔洞。检查 `board.geometry_issues`，遇到曲线、网格或描边填充时在官方编辑器中复核。
