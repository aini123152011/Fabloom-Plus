---
name: fabloom-enclosure
description: 在 Fabloom 工程明确要求设计、生成或验证实体外壳时使用。
---

# 结构

按本轮范围执行 `fabloom context <工程> --stage enclosure`，沿用用户指定的 `--only`。返回 `fabloom-enclosure` 时进入建模，范围缺失时按[设计入口](../fabloom-design/SKILL.md)核对交付要求。仅检查板边接口、安装孔和天线净空时使用 PCB 阶段。

核对 `mechanical.json` 的 `anchors` 和 `inspect` 返回的板框相对坐标。原点为左上角，向下为正。CAD 的纵轴向上时按板高减去纵坐标换算。分别检查接口插拔空间、按键行程、指示灯透光、传感器通风及天线净空。

在 `validate` 通过后生成独立 STEP 和 STL，回读 STEP 并核对实体数量、体积和相交情况。移动接口需联动开口，记录打印公差和实物试装结论。
