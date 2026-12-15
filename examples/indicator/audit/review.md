# 双路指示板验收

24 × 16 mm 双层板。原生原理图有 7 个器件、11 个编号引脚和 5 个网络。首次布局从已同步的空板创建，实际焊盘决定走线端点。KiCad 10.0.8 保存重载后 ERC、DRC、原理图一致性、契约和网表检查通过。复看电源方向、极性、信号走向、测试点、丝印、过孔及底层地铜。[原理图](revision/schematic/indicator.png) · [顶层](revision/front/front.png) · [底层](revision/back/back.png) · [原生检查](revision/attempt-1.json)

局部改版以 R1 的 (9, 5.5) mm 为基准，R2 向下偏移 6 mm，四段走线随焊盘重接。独立回读确认坐标和网表，图面复看通过。归档中的制造包对应初版。可用 `uv run fabloom revise-board examples/indicator examples/indicator-move.json products/indicator-adjust` 重新生成候选。[改版检查](move/attempt-1.json) · [差异](move/difference.json) · [调整后顶层](move/front/front.png) · [调整后底层](move/back/back.png)

Ngspice 两路独立激励均为 1.4985 mA，未激励支路为零。按同批目录价，每板两只 C21190 和两只 C2286 合计 0.0184 美元，100 块合计 1.84 美元。BOM 和 CPL 覆盖四个贴装件，三个裸铜点均无钢网开窗。实物亮度、电流和关断情况待测。[仿真](simulation.json) · [制造包复验](release.json) · [验收报告](assessment.json)
