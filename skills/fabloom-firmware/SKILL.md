---
name: fabloom-firmware
description: 按 Fabloom 的实际芯片引脚、启动条件和通信契约实现与验证固件。
---

# 固件

用 `validate` 核对 GPIO、封装脚号、复用功能和电平。检查启动脚、电源稳定时间、复位默认态和下载入口。由单一契约生成引脚文件，手工逻辑放在独立模块。完整源码仓库的温湿度板运行 `uv run python examples/climate/build.py`。安装工作区的 `.fabloom/examples/climate/build.py` 用于参考构建流程，运行前需备齐对应的产品契约、固件源码和工具链。

以已知校验向量、短帧、设备断开和重连场景验证传感器读取。交叉编译或在目标解释器加载。串口、无线、复位、冷启动与功耗应附实板记录，仿真结果单独注明。
