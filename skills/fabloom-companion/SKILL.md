---
name: fabloom-companion
description: 在 Fabloom 工程明确要求开发或验证上位机、串口或网络采集软件时使用。
---

# 主机采集

按本轮范围执行 `fabloom context <工程> --stage software`，沿用用户指定的 `--only`。返回 `fabloom-companion` 时进入开发，范围缺失时按[设计入口](../fabloom-design/SKILL.md)核对交付要求。串口引脚和电平由电气阶段处理。

先核对 `contracts/protocol.md` 的传输方式、帧边界、编码、版本、量纲和序号回绕。与设备端共用已知样本。隔离设备日志、错误帧和无效数值，保留时间和序号以追踪掉线。

用标准输入回放合格帧和坏帧，再以本机 UDP 验证实际端口和解析。按通信契约核对串口、波特率、帧格式、数据单位、时间和记录数。模拟断线、错误日志及超长帧，确认诊断进入标准错误流，重连后重新启动采集。
