---
name: fabloom-companion
description: 依据 Fabloom 通信契约开发串口或网络配套采集软件，验证数据和故障帧。
---

# 主机采集

先核对 `contracts/protocol.md` 的传输方式、帧边界、编码、版本、量纲和序号回绕。与设备端共用已知样本。隔离设备日志、错误帧和无效数值，保留时间和序号以追踪掉线。

用标准输入回放合格帧和坏帧，再以本机 UDP 验证实际端口和解析。温湿度示例入口为 `.fabloom/examples/climate/software/monitor.py`，源码仓库中为 `examples/climate/software/monitor.py`。串口使用 `--serial COM5`，按实际端口替换 COM5。核对 115200 bit/s、8N1、CSV 表头、数据单位、时间和记录数。模拟断线、错误日志及超长帧，确认诊断进入标准错误流，重连后重新启动采集。
