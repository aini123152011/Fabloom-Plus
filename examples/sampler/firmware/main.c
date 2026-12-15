/**
 * @file main.c
 * @brief STM32F030F4 双路采集，在复位默认的 8 MHz HSI 下轮询 ADC 与串口。
 *
 * 寄存器偏移和位号依据 ST 的 stm32f030x6.h。程序只使用栈和 Flash 常量，
 * 链接脚本检查可写静态数据，防止以后增加全局变量却遗漏启动初始化。
 */
#include <stdint.h>

#define REG32(address) (*(volatile uint32_t *)(address))
#define BIT(n) (UINT32_C(1) << (n))
#define RCC_AHBENR REG32(0x40021014)
#define RCC_APB2ENR REG32(0x40021018)
#define GPIOA_MODER REG32(0x48000000)
#define GPIOA_AFRH REG32(0x48000024)
#define USART1_CR1 REG32(0x40013800)
#define USART1_BRR REG32(0x4001380c)
#define USART1_ISR REG32(0x4001381c)
#define USART1_TDR REG32(0x40013828)
#define ADC_ISR REG32(0x40012400)
#define ADC_CR REG32(0x40012408)
#define ADC_CFGR2 REG32(0x40012410)
#define ADC_SMPR REG32(0x40012414)
#define ADC_CHSELR REG32(0x40012428)
#define ADC_DR REG32(0x40012440)
#define SYST_CSR REG32(0xe000e010)
#define SYST_RVR REG32(0xe000e014)
#define SYST_CVR REG32(0xe000e018)

/**
 * @brief 等待寄存器指定位进入目标状态，超时后由上层报告故障。
 *
 * Args:
 *     reg: 外设状态寄存器地址。
 *     mask: 待检查的位掩码。
 *     expected: 经过掩码后的目标值。
 * Returns:
 *     状态满足时为 1，超过轮询预算时为 0。
 */
static int wait_bits(volatile uint32_t *reg, uint32_t mask, uint32_t expected) {
    for (unsigned count = 0; count < 100000; ++count) {
        if ((*reg & mask) == expected) {
            return 1;
        }
    }
    return 0;
}

/**
 * @brief 发送单个 ASCII 字符，串口异常时触发系统复位。
 *
 * Args:
 *     value: 要发送的字符。
 */
static void send_char(char value) {
    if (!wait_bits(&USART1_ISR, BIT(7), BIT(7))) {
        REG32(0xe000ed0c) = 0x05fa0004;
        for (;;) {
            __asm volatile("nop");
        }
    }
    USART1_TDR = (uint8_t)value;
}

/**
 * @brief 输出一个固定四位的十进制 ADC 原始码。
 *
 * Args:
 *     value: 取值 0 至 4095 的转换结果。
 */
static void send_code(unsigned value) {
    static const unsigned weights[] = {1000, 100, 10, 1};
    for (unsigned i = 0; i < 4; ++i) {
        char digit = '0';
        while (value >= weights[i]) {
            value -= weights[i];
            ++digit;
        }
        send_char(digit);
    }
}

/**
 * @brief 以 PCLK/2 完成 ADC 校准和启动，选用 239.5 周期采样窗口。
 *
 * Returns:
 *     ADC 就绪返回 1，校准或启动超时返回 0。
 */
static int start_adc(void) {
    ADC_CFGR2 = BIT(30);
    ADC_CR = BIT(31);
    if (!wait_bits(&ADC_CR, BIT(31), 0)) {
        return 0;
    }
    // 校准后预留至少四个 ADC 时钟周期，避免过早置位 ADEN。
    for (volatile unsigned delay = 0; delay < 32; ++delay) {
        __asm volatile("nop");
    }
    ADC_SMPR = 7;
    ADC_ISR = BIT(0);
    ADC_CR = BIT(0);
    return wait_bits(&ADC_ISR, BIT(0), BIT(0));
}

/**
 * @brief 在单次转换完成后读取选定的模拟通道。
 *
 * Args:
 *     channel: PA0 或 PA1 对应的通道编号。
 * Returns:
 *     12 位原始码，等待超时返回 -1。
 */
static int sample(unsigned channel) {
    ADC_CHSELR = BIT(channel);
    ADC_CR |= BIT(2);
    if (!wait_bits(&ADC_ISR, BIT(2), BIT(2))) {
        return -1;
    }
    return (int)(ADC_DR & 0xfff);
}

/** @brief 复位入口，保留 SWD，每 100 ms 发送一组双通道结果。 */
void reset_handler(void) {
    RCC_AHBENR |= BIT(17);
    RCC_APB2ENR |= BIT(9) | BIT(14);
    (void)RCC_APB2ENR;
    GPIOA_AFRH = (GPIOA_AFRH & ~(15u << 4)) | BIT(4);
    GPIOA_MODER = (GPIOA_MODER & ~(3u << 18)) | BIT(19) | 15u;
    USART1_BRR = 833;
    USART1_CR1 = BIT(3) | BIT(0);
    SYST_RVR = 800000 - 1;
    SYST_CVR = 0;
    SYST_CSR = BIT(2) | BIT(0);
    int ready = start_adc();
    for (;;) {
        while (!(SYST_CSR & BIT(16))) {
            __asm volatile("nop");
        }
        int a0 = ready ? sample(0) : -1;
        int a1 = a0 >= 0 ? sample(1) : -1;
        if (a1 < 0) {
            ready = 0;
            send_char('E');
            send_char('R');
            send_char('R');
        } else {
            send_code((unsigned)a0);
            send_char(',');
            send_code((unsigned)a1);
        }
        send_char('\r');
        send_char('\n');
    }
}

/** @brief 保留异常现场，便于调试器读取堆栈。 */
static void fault_handler(void) {
    for (;;) {
        __asm volatile("nop");
    }
}

extern const uint32_t stack_top;
__attribute__((used, section(".vectors")))
const uintptr_t vectors[48] = {
    [0] = (uintptr_t)&stack_top,
    [1] = (uintptr_t)reset_handler,
    [2 ... 47] = (uintptr_t)fault_handler,
};
