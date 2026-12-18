/* Minimal AK3918 BootROM UART payload: prints a message, then returns to shell. */
.syntax unified
.arch armv5te
.arm

.global _start
_start:
    ldr     r4, =0x20130000      @ BootROM UART base
    adr     r5, message
next_char:
    ldrb    r0, [r5], #1
    cmp     r0, #0
    bxeq    lr                   @ end of string: return to H322LS_UART_BOOT>#
    lsl     r1, r0, #16
    str     r1, [r4, #0x0c]      @ TX data register (bits 23:16)
wait_tx:
    ldr     r2, [r4, #0x18]
    tst     r2, #0x80000000
    bne     wait_tx
    b       next_char

message:
    .asciz "Hello from AK3918 BootROM!\r\n"
    .balign 4
    .ltorg

