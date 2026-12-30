/*
 * Write an 8 MiB SPI NOR image to the EV330 boot flash over UART.
 *
 * Handshake:
 *   emits "WPSI", waits 10 s for the user to remove the SPI short,
 *   erases the chip (0x06 WREN + 0xC7 chip erase + status poll),
 *   emits "WRDY", receives 8 MiB raw bytes from UART and page-programs
 *   0x02 pages (256 bytes each), emitting "WDUN" when done.
 */
.syntax unified
.arch armv5te
.arm

.equ FLASH_SIZE,  0x00800000
.equ PAGE_BUF,    0x48000800
.equ UART_BASE,   0x20130000
.equ UART_RXBUF,  0x48001080
.equ UART_TXBUF,  0x48001000
.equ L2_BASE,     0x20140000
.equ SPI_BASE,    0x20120000
.equ GPIO_BASE,   0x20170000
.equ WDT_CFG1,    0x080000E4
.equ WDT_CFG2,    0x080000E8

.global _start
_start:
    push    {r4, r5, r6, r7, r8, r9, r10, r11, lr}

    @ Save timer5 (SYSCTRL 0xD4/0xD8) for the pre-write delay.
    ldr     r1, =0x080000D4
    ldr     r2, [r1]
    ldr     r3, [r1, #4]
    push    {r2, r3}

    @ Max watchdog timeout.
    ldr     r1, =WDT_CFG1
    ldr     r2, =0x55FFFFFF
    str     r2, [r1]
    ldr     r1, =WDT_CFG2
    ldr     r2, =0xAA000003
    str     r2, [r1]

    ldr     r6, =SPI_BASE
    ldr     r7, =UART_BASE
    ldr     r8, =L2_BASE
    ldr     r9, =UART_TXBUF

    @ Emit "WPSI" before touching SPI.
    ldr     r2, =0x49535057       @ W P S I
    mov     r3, #4
1:  mov     r0, r2
    and     r0, r0, #0xff
    bl      uart_putc
    lsr     r2, r2, #8
    subs    r3, r3, #1
    bne     1b

    @ 10 s for the user to remove the SPI short.
    ldr     r0, =10000000
    bl      delay_us

    @ Enable SPI0 clock/reset (SYSCTRL bit5).
    ldr     r0, =0x0800001C
    ldr     r1, [r0]
    bic     r1, r1, #0x20
    str     r1, [r0]
    ldr     r0, =0x08000020
    ldr     r1, [r0]
    orr     r1, r1, #0x20
    str     r1, [r0]
    ldr     r1, [r0]
    bic     r1, r1, #0x20
    str     r1, [r0]

    @ EV330 1-line SPI pinmux.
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

    @ Pin25 as GPIO output, initially high (CS deasserted).
    ldr     r0, =0x080000DC
    ldr     r1, [r0]
    bic     r1, r1, #1
    str     r1, [r0]
    ldr     r0, =GPIO_BASE
    ldr     r1, =0x02000000
    ldr     r2, [r0, #0x0C]
    orr     r2, r2, r1
    str     r2, [r0, #0x0C]
    ldr     r2, [r0]
    orr     r2, r2, r1
    str     r2, [r0]

    @ Save SPI registers.
    ldr     r10, [r6]
    ldr     r11, [r6, #8]
    mov     r0, #0
    str     r0, [r6, #8]

    @ WREN (0x06)
    bl      cs_low
    ldr     r0, =0x00001F72
    str     r0, [r6]
    mov     r0, #1
    str     r0, [r6, #0x0C]
2:  ldr     r0, [r6, #4]
    tst     r0, #4
    beq     2b
    mov     r0, #0x06
    str     r0, [r6, #0x18]
3:  ldr     r0, [r6, #4]
    tst     r0, #0x100
    beq     3b
    bl      cs_high
    mov     r0, #1
    bl      delay_us

    @ Chip erase (0xC7)
    bl      cs_low
    ldr     r0, =0x00001F72
    str     r0, [r6]
    mov     r0, #1
    str     r0, [r6, #0x0C]
4:  ldr     r0, [r6, #4]
    tst     r0, #4
    beq     4b
    mov     r0, #0xC7
    str     r0, [r6, #0x18]
5:  ldr     r0, [r6, #4]
    tst     r0, #0x100
    beq     5b
    bl      cs_high

    @ Poll status until WIP clears.
erase_wait:
    bl      cs_low
    ldr     r0, =0x00001F72
    str     r0, [r6]
    mov     r0, #1
    str     r0, [r6, #0x0C]
6:  ldr     r0, [r6, #4]
    tst     r0, #4
    beq     6b
    mov     r0, #0x05
    str     r0, [r6, #0x18]
7:  ldr     r0, [r6, #4]
    tst     r0, #0x100
    beq     7b
    ldr     r0, =0x00001F71
    str     r0, [r6]
    mov     r0, #1
    str     r0, [r6, #0x0C]
8:  ldr     r0, [r6, #4]
    tst     r0, #0x100
    beq     8b
    ldr     r3, [r6, #0x1C]
    bl      cs_high
    tst     r3, #1
    bne     erase_wait

    @ Reset UART RX ring and consumer offset.
    ldr     r0, [r7]
    orr     r0, r0, #0x20000000
    str     r0, [r7]
    ldr     r0, [r8, #0x8C]
    orr     r0, r0, #0x00020000
    str     r0, [r8, #0x8C]
    mov     r5, #0

    @ Emit "WRDY" and wait for raw image bytes.
    ldr     r2, =0x59445257       @ W R D Y
    mov     r3, #4
9:  mov     r0, r2
    and     r0, r0, #0xff
    bl      uart_putc
    lsr     r2, r2, #8
    subs    r3, r3, #1
    bne     9b

    mov     r4, #0                @ flash offset
page_loop:
    cmp     r4, #FLASH_SIZE
    bcs     done

    @ Feed watchdog once per page.
    ldr     r0, =WDT_CFG2
    ldr     r1, =0xAA000003
    str     r1, [r0]

    @ Receive 256 bytes into PAGE_BUF as 64 packed 32-bit words.
    @ (Use word stores: byte stores to the L2 SRAM replicate across the word
    @ on this SoC, which previously caused every 4th byte to repeat 4 times.)
    ldr     r12, =PAGE_BUF
    mov     r3, #64
recv_word_loop:
    bl      uart_getc
    mov     r2, r0
    bl      uart_getc
    orr     r2, r2, r0, lsl #8
    bl      uart_getc
    orr     r2, r2, r0, lsl #16
    bl      uart_getc
    orr     r2, r2, r0, lsl #24
    str     r2, [r12], #4
    subs    r3, r3, #1
    bne     recv_word_loop

    @ WREN
    bl      cs_low
    ldr     r0, =0x00001F72
    str     r0, [r6]
    mov     r0, #1
    str     r0, [r6, #0x0C]
10: ldr     r0, [r6, #4]
    tst     r0, #4
    beq     10b
    mov     r0, #0x06
    str     r0, [r6, #0x18]
11: ldr     r0, [r6, #4]
    tst     r0, #0x100
    beq     11b
    bl      cs_high
    mov     r0, #1
    bl      delay_us

    @ Page program (0x02)
    bl      cs_low
    ldr     r0, =0x00001F72
    str     r0, [r6]
    mov     r0, #260
    str     r0, [r6, #0x0C]

    ldr     r1, =0x00000002
    and     r2, r4, #0x00FF0000
    lsr     r2, r2, #8
    orr     r1, r1, r2
    and     r2, r4, #0x0000FF00
    lsl     r2, r2, #8
    orr     r1, r1, r2
    and     r2, r4, #0x000000FF
    lsl     r2, r2, #24
    orr     r1, r1, r2
12: ldr     r0, [r6, #4]
    tst     r0, #4
    beq     12b
    str     r1, [r6, #0x18]

    ldr     r2, =PAGE_BUF
    mov     r3, #64
send_words:
13: ldr     r0, [r6, #4]
    tst     r0, #4
    beq     13b
    ldr     r1, [r2], #4
    str     r1, [r6, #0x18]
    subs    r3, r3, #1
    bne     send_words

14: ldr     r0, [r6, #4]
    tst     r0, #0x100
    beq     14b
    bl      cs_high

    @ Poll status until WIP clears.
page_wait:
    bl      cs_low
    ldr     r0, =0x00001F72
    str     r0, [r6]
    mov     r0, #1
    str     r0, [r6, #0x0C]
15: ldr     r0, [r6, #4]
    tst     r0, #4
    beq     15b
    mov     r0, #0x05
    str     r0, [r6, #0x18]
16: ldr     r0, [r6, #4]
    tst     r0, #0x100
    beq     16b
    ldr     r0, =0x00001F71
    str     r0, [r6]
    mov     r0, #1
    str     r0, [r6, #0x0C]
17: ldr     r0, [r6, #4]
    tst     r0, #0x100
    beq     17b
    ldr     r3, [r6, #0x1C]
    bl      cs_high
    tst     r3, #1
    bne     page_wait

    add     r4, r4, #256
    b       page_loop

done:
    @ Emit "WDUN".
    ldr     r2, =0x4E554457       @ W D U N
    mov     r3, #4
18: mov     r0, r2
    and     r0, r0, #0xff
    bl      uart_putc
    lsr     r2, r2, #8
    subs    r3, r3, #1
    bne     18b

    @ Restore SPI and release CS.
    ldr     r6, =SPI_BASE
    ldr     r0, =0x00001F50
    str     r0, [r6]
    str     r10, [r6]
    str     r11, [r6, #8]
    bl      cs_high

    @ Restore timer5.
    pop     {r2, r3}
    ldr     r1, =0x080000D4
    str     r2, [r1]
    str     r3, [r1, #4]

    pop     {r4, r5, r6, r7, r8, r9, r10, r11, pc}

cs_low:
    ldr     r0, =GPIO_BASE
    ldr     r1, =0x02000000
    ldr     r2, [r0, #0x0C]
    bic     r2, r2, r1
    str     r2, [r0, #0x0C]
    bx      lr

cs_high:
    ldr     r0, =GPIO_BASE
    ldr     r1, =0x02000000
    ldr     r2, [r0, #0x0C]
    orr     r2, r2, r1
    str     r2, [r0, #0x0C]
    bx      lr

uart_putc:
    ldr     r1, [r8, #0x8C]
    orr     r1, r1, #0x10000
    str     r1, [r8, #0x8C]
    str     r0, [r9]
    mov     r1, #0
    str     r1, [r9, #0x3C]
    ldr     r1, [r7]
    orr     r1, r1, #0x10000000
    str     r1, [r7]
    ldr     r1, [r7, #4]
    orr     r1, r1, #0x10000
    orr     r1, r1, #0x10
    str     r1, [r7, #4]
uw: ldr     r1, [r7, #4]
    tst     r1, #0x80000
    beq     uw
    bx      lr

@ Receive one byte from the old UART RX ring; returns in r0, uses r5 offset.
uart_getc:
    ldr     r1, [r7, #8]
    lsr     r1, r1, #13
    and     r1, r1, #0x7f
    cmp     r1, r5
    beq     uart_getc
    ldr     r1, =UART_RXBUF
    ldrb    r0, [r1, r5]
    add     r5, r5, #1
    cmp     r5, #128
    moveq   r5, #0
    bx      lr

delay_us:
    ldr     r1, =0x080000D4
    ldr     r2, =12
    mul     r3, r0, r2
    str     r3, [r1]
    mov     r2, #0
    str     r2, [r1, #4]
    ldr     r2, =0x71000000
    str     r2, [r1, #4]
dw: ldr     r2, [r1, #4]
    tst     r2, #0x08000000
    beq     dw
    ldr     r2, =0x40000000
    str     r2, [r1, #4]
    bx      lr

    .ltorg
