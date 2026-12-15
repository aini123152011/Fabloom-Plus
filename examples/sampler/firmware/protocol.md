# 采集板固件

从工作台根目录运行 `uv run --with ziglang==0.13.0 python examples/sampler/build.py`。使用 ST-LINK 连接 TP6、TP7、TP8 和共地，TP1 由外部 3.3 V 稳压供电并接调试器参考电压。用 STM32CubeProgrammer 通过 SWD 将 `sampler.bin` 写入 `0x08000000` 并执行校验。BOOT0 通过 R3 下拉，复位后检查输出。

TP5 连接 3.3 V USB 转串口的 RX，TP2 共地。串口 9600 bit/s、8N1，每约 100 ms 发送 `1241,2482` 形式的一行，末尾为 CRLF。两个十进制字段均为四位，依次表示 PA0、PA1 的 12 位读数，范围 0000 至 4095。按实测 VDDA 乘以读数再除以 4095 估算电压。ADC 超时会持续输出 `ERR`，核对供电后复位并保留日志。

寄存器偏移和位号取自 ST 官方器件头文件，时钟采用上电默认的 8 MHz HSI。串口误差、采集精度及启动行为按样板验收计划记录。[ST 官方寄存器定义](https://github.com/STMicroelectronics/cmsis-device-f0/blob/master/Include/stm32f030x6.h)
