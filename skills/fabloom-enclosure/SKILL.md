---
name: fabloom-enclosure
description: 根据 Fabloom 的实际板框、器件定位点和孔位生成可复核的参数化外壳。
---

# 结构

安装工作区中的 `examples/` 路径从 `.fabloom/examples/` 查找，完整产品和契约见源码仓库。

核对 `mechanical.json` 的 `anchors` 和 `inspect` 返回的板框相对坐标。原点为左上角，向下为正。CAD 的纵轴向上时按板高减去纵坐标换算。分别检查接口插拔空间、按键行程、指示灯透光、传感器通风及天线净空。

在 `validate` 通过后生成独立 STEP 和 STL，回读 STEP 并核对实体数量、体积和相交情况。移动接口需联动开口，记录打印公差和实物试装结论。首例见 `examples/climate/enclosure/case.py`。
