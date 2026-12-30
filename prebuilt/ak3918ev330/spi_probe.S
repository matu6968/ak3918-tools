.syntax unified
.arch armv5te
.arm
.equ UART_BASE,  0x20130000
.equ L2_BASE,    0x20140000
.equ UART_TXBUF, 0x48001000
.equ SPI_BASE,   0x20120000

.macro PC ch
    mov r0, #\ch
    bl uart_putc
.endm
.macro HEXREG ch, addr
    PC \ch
    PC '='
    ldr r1, =\addr
    ldr r0, [r1]
    bl print_hex32
    PC 10
.endm

.global _start
_start:
    push {r4, r5, r6, r7, r8, r9, lr}
    ldr r7, =UART_BASE
    ldr r8, =L2_BASE
    ldr r9, =UART_TXBUF

    HEXREG 'a', 0x0800001C
    HEXREG 'b', 0x08000020
    HEXREG 'c', 0x08000074
    HEXREG 'd', 0x080000DC
    HEXREG 'e', 0x20170000
    HEXREG 'f', 0x2017000C
    HEXREG 'g', 0x20120000
    HEXREG 'h', 0x20120004
    HEXREG 'i', 0x2012000C

    @ clock gate/reset, pinmux, GPIO25 CS
    ldr r0, =0x0800001C
    ldr r1, [r0]
    bic r1, r1, #0x20
    str r1, [r0]
    ldr r0, =0x08000020
    ldr r1, [r0]
    orr r1, r1, #0x20
    str r1, [r0]
    ldr r1, [r0]
    bic r1, r1, #0x20
    str r1, [r0]
    ldr r0, =0x080000DC
    ldr r1, [r0]
    bic r1, r1, #1
    str r1, [r0]
    ldr r0, =0x20170000
    ldr r1, =0x02000000
    ldr r2, [r0, #0x0C]
    bic r2, r2, r1
    str r2, [r0, #0x0C]
    ldr r2, [r0]
    orr r2, r2, r1
    str r2, [r0]

    ldr r6, =SPI_BASE
    mov r0, #0
    str r0, [r6, #8]
    ldr r0, =0x00001F72
    str r0, [r6]
    HEXREG 'j', 0x0800001C
    HEXREG 'k', 0x08000020
    HEXREG 'l', 0x080000DC
    HEXREG 'm', 0x20170000
    HEXREG 'n', 0x2017000C
    HEXREG 'o', 0x20120000
    HEXREG 'p', 0x20120004

    @ send JEDEC ID 0x9F
    mov r0, #1
    str r0, [r6, #0x0C]
w1: ldr r0, [r6, #4]
    tst r0, #4
    beq w1
    mov r0, #0x9F
    str r0, [r6, #0x18]
w2: ldr r0, [r6, #4]
    tst r0, #0x100
    beq w2
    ldr r0, =0x00001F71
    str r0, [r6]
    mov r0, #3
    str r0, [r6, #0x0C]
w3: ldr r0, [r6, #4]
    tst r0, #0x40
    beq w3
    ldr r0, [r6, #0x1C]
    mov r4, r0
    PC 'J'
    PC '='
    mov r0, r4
    bl print_hex32
    PC 10

    @ release CS
    ldr r0, =0x20170000
    ldr r1, =0x02000000
    ldr r2, [r0, #0x0C]
    orr r2, r2, r1
    str r2, [r0, #0x0C]

    POPRET:
    pop {r4, r5, r6, r7, r8, r9, pc}

uart_putc:
    ldr r1, [r8, #0x8C]
    orr r1, r1, #0x10000
    str r1, [r8, #0x8C]
    str r0, [r9]
    mov r1, #0
    str r1, [r9, #0x3C]
    ldr r1, [r7]
    orr r1, r1, #0x10000000
    str r1, [r7]
    ldr r1, [r7, #4]
    orr r1, r1, #0x10000
    orr r1, r1, #0x10
    str r1, [r7, #4]
uw: ldr r1, [r7, #4]
    tst r1, #0x80000
    beq uw
    bx lr

print_hex32:
    push {r4, r5, lr}
    mov r4, r0
    mov r5, #8
ph: mov r0, r4
    lsr r0, r0, #28
    cmp r0, #10
    addlo r0, r0, #48
    addhs r0, r0, #55
    bl uart_putc
    lsl r4, r4, #4
    subs r5, r5, #1
    bne ph
    pop {r4, r5, pc}

    .ltorg
