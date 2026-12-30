/*
 * Minimal AK3918 BootROM UART payload: prints a message, then returns to shell.
 *
 * AV130 / AV100 / EV300L use the newer FIFO UART (TX data at +0x0c, TX busy
 * bit 31 of +0x18).  EV200 / EV300 / EV330 / AK3918EN080 use the older UART
 * with no data register: the byte is put in the L2 TX buffer at 0x48001000
 * and CONF2 (+0x04) starts a one-byte send.  Pick the right path from the
 * SYSCTRL chip ID so the same payload works on both families.
 */
.syntax unified
.arch armv5te
.arm

.global _start
_start:
    push    {r4, r5, r6, r7, lr}
    ldr     r6, =0x08000000      @ SYSCTRL chip ID register
    ldr     r0, [r6]
    lsr     r0, r0, #24
    cmp     r0, #0x53            @ 0x535335xx / 0x535434xx = newer FIFO UART
    adr     r5, message
    beq     new_uart

    @ Old AK39xx UART (EV200/EV300/EV330/EN080): no data register.
    ldr     r4, =0x20130000      @ UART0 register base
    ldr     r6, =0x20140000      @ L2 buffer controller
    ldr     r7, =0x48001000      @ UART0 TX buffer in L2 memory
old_next_char:
    ldrb    r0, [r5], #1
    cmp     r0, #0
    beq     done                 @ end of string: return to shell
    ldr     r2, [r6, #0x8c]
    orr     r2, r2, #0x10000     @ clear UART0 L2 buffer state
    str     r2, [r6, #0x8c]
    str     r0, [r7]             @ byte to send
    mov     r2, #0
    str     r2, [r7, #0x3c]      @ touch block marker
    ldr     r2, [r4]
    orr     r2, r2, #0x10000000  @ CONF1: clear TX state
    str     r2, [r4]
    ldr     r2, [r4, #4]
    orr     r2, r2, #0x00010000  @ CONF2: start sending
    orr     r2, r2, #0x00000010  @ CONF2 bits 15:4: count = 1 byte
    str     r2, [r4, #4]
old_wait_tx:
    ldr     r2, [r4, #4]
    tst     r2, #0x00080000      @ CONF2 bit 19: TX done / idle
    beq     old_wait_tx
    b       old_next_char

new_uart:
    ldr     r4, =0x20130000      @ BootROM UART base
new_next_char:
    ldrb    r0, [r5], #1
    cmp     r0, #0
    beq     done                 @ end of string: return to shell
    lsl     r1, r0, #16
    str     r1, [r4, #0x0c]      @ TX data register (bits 23:16)
new_wait_tx:
    ldr     r2, [r4, #0x18]
    tst     r2, #0x80000000
    bne     new_wait_tx
    b       new_next_char

done:
    pop     {r4, r5, r6, r7, pc}

message:
    .asciz "Hello from AK3918 BootROM!\r\n"
    .balign 4
    .ltorg
