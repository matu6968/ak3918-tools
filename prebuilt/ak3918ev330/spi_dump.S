/*
 * Dump SPI NOR flash over the old AK3918EV330 UART.
 *
 * Protocol: after "go", emits the 4-byte marker "SPID", waits 10 seconds
 * so the user can remove any SPI short used to enter BootROM, then streams
 * FLASH_SIZE raw bytes read from SPI0 (0x20120000) using 0x03 READ.
 * No DDR is needed; it runs entirely from L2 SRAM at 0x48000000.
 */
.syntax unified
.arch armv5te
.arm

.ifndef FLASH_SIZE
.equ FLASH_SIZE, 0x00800000
.endif

.equ UART_BASE,   0x20130000
.equ L2_BASE,     0x20140000
.equ UART_TXBUF,  0x48001000
.equ SPI_BASE,    0x20120000
.equ WDT_CFG1,    0x080000E4
.equ WDT_CFG2,    0x080000E8

.global _start
_start:
    push    {r4, r5, r6, r7, r8, r9, r10, r11, lr}

    @ Save timer5 (SYSCTRL 0xD4/0xD8) for the pre-dump delay.
    ldr     r1, =0x080000D4
    ldr     r2, [r1]
    ldr     r3, [r1, #4]
    push    {r2, r3}

    @ Keep the watchdog from resetting during the long dump.
    ldr     r1, =WDT_CFG1
    ldr     r2, =0x55FFFFFF
    str     r2, [r1]
    ldr     r1, =WDT_CFG2
    ldr     r2, =0xAA000003
    str     r2, [r1]

    ldr     r7, =UART_BASE
    ldr     r8, =L2_BASE
    ldr     r9, =UART_TXBUF

    @ Emit "SPID" marker before touching SPI at all.
    ldr     r2, =0x44495053       @ bytes S P I D
    mov     r3, #4
marker_loop:
    mov     r0, r2
    and     r0, r0, #0xff
    bl      uart_putc
    lsr     r2, r2, #8
    subs    r3, r3, #1
    bne     marker_loop

    @ Give the user time to remove any SPI flash short used to enter BootROM.
    ldr     r0, =10000000         @ 10 seconds
    bl      delay_us

    ldr     r6, =SPI_BASE

    @ Make sure SPI0 is clocked and out of reset (SYSCTRL gate/reset bit 5).
    ldr     r0, =0x0800001C
    ldr     r1, [r0]
    bic     r1, r1, #0x00000020
    str     r1, [r0]              @ gate: 0 = on
    ldr     r0, =0x08000020
    ldr     r1, [r0]
    orr     r1, r1, #0x00000020
    str     r1, [r0]              @ reset assert
    ldr     r1, [r0]
    bic     r1, r1, #0x00000020
    str     r1, [r0]              @ reset release

    @ Configure EV330 1-line SPI0 pinmux (same values the vendor first stage
    @ uses): CON3 bits 0..1 + 9..13, CON0 bit 25.  Then put pin25 back to GPIO
    @ for active-low chip select.
    ldr     r0, =0x080000DC
    ldr     r1, [r0]
    ldr     r2, =0x00003E03
    orr     r1, r1, r2
    str     r1, [r0]
    ldr     r0, =0x08000074
    ldr     r1, [r0]
    ldr     r2, =0x02000000
    orr     r1, r1, r2
    str     r1, [r0]

    @ EV330 boards use GPIO25 (active low) as the boot flash chip select.
    @ Select pin25 as GPIO (SHAREPIN_CON3 bit0 = 0) and drive it low.
    ldr     r0, =0x080000DC
    ldr     r1, [r0]
    bic     r1, r1, #1
    str     r1, [r0]
    ldr     r0, =0x20170000       @ GPIO controller
    ldr     r1, =0x02000000       @ bit 25
    ldr     r2, [r0, #0x0C]       @ OUT bank0
    bic     r2, r2, r1
    str     r2, [r0, #0x0C]       @ CS low before enabling output
    ldr     r2, [r0]              @ DIR bank0
    orr     r2, r2, r1
    str     r2, [r0]

    @ Save SPI control registers.
    ldr     r10, [r6]             @ old CON
    ldr     r11, [r6, #8]         @ old INT

    mov     r0, #0
    str     r0, [r6, #8]          @ INT = 0
    ldr     r0, =0x00001F72       @ EN|MS|CS|div=31|TX-only (ARRM)
    str     r0, [r6]

    @ 0x03 READ command, 24-bit address 0x000000.
    mov     r0, #4
    str     r0, [r6, #0x0C]       @ CNT = 4
spi_wait_tx:
    ldr     r0, [r6, #4]
    tst     r0, #0x00000004       @ TX half-empty
    beq     spi_wait_tx
    mov     r0, #0x00000003       @ opcode 0x03 + address bytes 00 00 00
    str     r0, [r6, #0x18]       @ OUT
spi_wait_cmd:
    ldr     r0, [r6, #4]
    tst     r0, #0x00000100       @ TRANSF done
    beq     spi_wait_cmd

    @ Switch to RX-only (TGDM), keep CS asserted.
    ldr     r0, =0x00001F71
    str     r0, [r6]

    ldr     r4, =FLASH_SIZE
    mov     r5, #256
chunk_loop:
    cmp     r4, #0
    beq     dump_done

    @ Feed watchdog once per 256-byte chunk.
    ldr     r1, =WDT_CFG2
    ldr     r2, =0xAA000003
    str     r2, [r1]

    mov     r0, #256
    str     r0, [r6, #0x0C]       @ CNT = 256 bytes
    mov     r12, #256
read_word_loop:
    ldr     r0, [r6, #4]
    tst     r0, #0x00000040       @ RXHFULL (4-byte word ready)
    beq     read_word_loop
    ldr     r2, [r6, #0x1C]       @ IN word, 4 bytes little-endian
    mov     r3, #4
emit_word_loop:
    mov     r0, r2
    and     r0, r0, #0xff
    bl      uart_putc
    lsr     r2, r2, #8
    subs    r3, r3, #1
    bne     emit_word_loop
    subs    r12, r12, #4
    bne     read_word_loop

spi_wait_chunk:
    ldr     r0, [r6, #0x0C]       @ CNT
    cmp     r0, #0
    bne     spi_wait_chunk

    subs    r4, r4, #256
    b       chunk_loop

dump_done:
    @ Restore SPI controller state.
    ldr     r6, =SPI_BASE
    ldr     r0, =0x00001F50       @ CS deasserted
    str     r0, [r6]
    str     r10, [r6]             @ old CON
    str     r11, [r6, #8]         @ old INT

    @ Release flash CS: GPIO25 high.
    ldr     r0, =0x20170000
    ldr     r1, =0x02000000
    ldr     r2, [r0, #0x0C]
    orr     r2, r2, r1
    str     r2, [r0, #0x0C]

    @ Restore timer5.
    pop     {r2, r3}
    ldr     r1, =0x080000D4
    str     r2, [r1]
    str     r3, [r1, #4]

    pop     {r4, r5, r6, r7, r8, r9, r10, r11, pc}

@ r0 = byte to send; uses r7 UART base, r8 L2 base, r9 TX buffer; clobbers r1.
uart_putc:
    ldr     r1, [r8, #0x8c]
    orr     r1, r1, #0x00010000
    str     r1, [r8, #0x8c]
    str     r0, [r9]
    mov     r1, #0
    str     r1, [r9, #0x3c]
    ldr     r1, [r7]
    orr     r1, r1, #0x10000000
    str     r1, [r7]
    ldr     r1, [r7, #4]
    orr     r1, r1, #0x00010000
    orr     r1, r1, #0x00000010
    str     r1, [r7, #4]
uart_wait:
    ldr     r1, [r7, #4]
    tst     r1, #0x00080000
    beq     uart_wait
    bx      lr

@ Delay in microseconds using SYSCTRL timer5 (12 MHz count).
delay_us:
    ldr     r1, =0x080000D4
    ldr     r2, =12
    mul     r3, r0, r2
    str     r3, [r1]
    mov     r2, #0
    str     r2, [r1, #4]
    ldr     r2, =0x71000000
    str     r2, [r1, #4]
delay_wait:
    ldr     r2, [r1, #4]
    tst     r2, #0x08000000
    beq     delay_wait
    ldr     r2, =0x40000000
    str     r2, [r1, #4]
    bx      lr

    .ltorg
