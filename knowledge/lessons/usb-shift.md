# USB-C 改版中随接口移动的约束

在 Climate C3 上单独右移 J1 时，屏蔽脚与 R2 的 CC2 焊盘相碰。原生检查同时报告短路、器件外框重叠、阻焊桥和文字相交。改版脚本据接口中心计算 R2、过孔、走线和标注位置。检查范围包括原生网表、孔位、封装、丝印与外壳开口。[初次报告](../../examples/climate/audit/revision/first-attempt.json) · [复查结果](../../examples/climate/audit/revision/native.json)

KiCad 默认规则允许部分丝印压在被盖油的过孔上。该板 `BOOT` 末尾在第一次目视复核时碰到过孔。把丝印移到按键左上方后再次查看渲染图。换封装时需重新查脚位与 Courtyard，尤其要核对 LED 极性、USB-C 屏蔽脚编号和模组热孔孔径。
