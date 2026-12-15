# 通信协议

MicroPython 的 UART0 控制台使用 115200 bit/s、8N1、3.3 V。TP1 为板端 RX，TP2 为板端 TX，TP3 接地。串口按 UTF-8 每行一个 JSON 对象。可选 UDP 每报文一个对象，默认端口 51440。设备启动日志可能出现在串口上。

```json
{"v":1,"seq":0,"temp_c":25.0,"rh_pct":50.0}
```

每两秒采样一次。`v` 为整数版本 1。`seq` 从 0 递增至 65535 后回绕，重启归零。`temp_c` 为摄氏温度，`rh_pct` 为 0 至 100 的相对湿度。故障帧含 `error` 字段，取值为 `sensor`、`wifi_config` 或 `udp`。上位机按接收时间记 UTC，只将合格样本写入 CSV。
