/* STM32F030F4，16 KiB Flash 与 4 KiB SRAM。 */
ENTRY(reset_handler)
MEMORY {
    FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 16K
    RAM (rw) : ORIGIN = 0x20000000, LENGTH = 4K
}
stack_top = ORIGIN(RAM) + LENGTH(RAM);
SECTIONS {
    .vectors : { KEEP(*(.vectors)) } > FLASH
    .text : { *(.text*) *(.rodata*) } > FLASH
    .ARM.exidx : { *(.ARM.exidx*) } > FLASH
    .data : { *(.data*) *(.bss*) *(COMMON) } > RAM
    ASSERT(SIZEOF(.data) == 0, "Writable globals need startup initialization")
    ASSERT(SIZEOF(.vectors) == 192, "Invalid Cortex-M0 vector table")
}
