/*
 * AK3918EN080 DDR2 init helper extracted from ipc1824.bin (magic AKSH_240).
 * The header script only contains register writes and delay markers, so run
 * them directly instead of calling an AV130-specific BootROM interpreter.
 */
.syntax unified
.arch armv5te
.arm

.global _start
_start:
    push    {r4, r5, r6, r7, r8, lr}

    @ Save timer5 (SYSCTRL 0xD4/0xD8) so the shell's own timers are untouched.
    ldr     r1, =0x080000D4
    ldr     r7, [r1]
    ldr     r8, [r1, #4]

    @ The BootROM shell services the watchdog while waiting for input, but a
    @ busy-wait payload does not.  Give it the maximum timeout before the DDR
    @ script delays so it does not reset back into the flash U-Boot.
    ldr     r1, =0x080000E4
    ldr     r2, =0x55FFFFFF      @ watchdog load, 0x55 key, ~357 s
    str     r2, [r1]
    ldr     r1, =0x080000E8
    ldr     r2, =0xAA000003      @ enable + feed, 0xAA key
    str     r2, [r1]

    @ The BootROM already runs the CPU clock the shell expects; do not touch
    @ SYSCTRL 0x08000004 here (the header script value is only needed on a
    @ cold flash boot and can disturb the live UART shell clock).
    ldr     r0, =200
    bl      delay_us

    ldr     r1, =0x21000078
    ldr     r2, =0x00009041
    str     r2, [r1]
    ldr     r1, =0x21000004
    ldr     r2, =0x0d493315
    str     r2, [r1]
    ldr     r1, =0x21000008
    ldr     r2, =0x00145133
    str     r2, [r1]
    ldr     r1, =0x21000000
    ldr     r2, =0x00104c90
    str     r2, [r1]

    ldr     r1, =0x21000010
    ldr     r2, =0x02000000
    str     r2, [r1]
    ldr     r2, =0x02f00000
    str     r2, [r1]
    ldr     r2, =0x02a00400
    str     r2, [r1]
    ldr     r2, =0x02820000
    str     r2, [r1]
    ldr     r2, =0x02830000
    str     r2, [r1]
    ldr     r2, =0x02810402
    str     r2, [r1]
    ldr     r2, =0x02800532
    str     r2, [r1]
    ldr     r2, =0x02a00400
    str     r2, [r1]
    ldr     r2, =0x02c00000
    str     r2, [r1]
    ldr     r2, =0x02c00000
    str     r2, [r1]
    ldr     r2, =0x02800432
    str     r2, [r1]
    ldr     r0, =200
    bl      delay_us

    ldr     r1, =0x21000010
    ldr     r2, =0x02810782
    str     r2, [r1]
    ldr     r2, =0x02810402
    str     r2, [r1]
    ldr     r2, =0x02f00000
    str     r2, [r1]
    ldr     r1, =0x2100000c
    ldr     r2, =0x00000a8b
    str     r2, [r1]
    ldr     r1, =0x21000020
    ldr     r2, =0x00000003
    str     r2, [r1]
    ldr     r0, =200
    bl      delay_us

    ldr     r1, =0x21000024
    ldr     r2, =0x00000001
    str     r2, [r1]
    ldr     r0, =500000
    bl      delay_us

    @ Restore timer5 before returning to the shell.
    ldr     r1, =0x080000D4
    str     r7, [r1]
    str     r8, [r1, #4]

    pop     {r4, r5, r6, r7, r8, pc}

@ Delay in microseconds using SYSCTRL timer5 (12 MHz count).
delay_us:
    ldr     r1, =0x080000D4
    ldr     r2, =12
    mul     r3, r0, r2
    str     r3, [r1]              @ CTRL1: load = us * 12
    mov     r2, #0
    str     r2, [r1, #4]          @ CTRL2: stop
    ldr     r2, =0x71000000       @ clear + reload + enable + one-shot
    str     r2, [r1, #4]
delay_wait:
    ldr     r2, [r1, #4]
    tst     r2, #0x08000000       @ expired flag (bit 27)
    beq     delay_wait
    ldr     r2, =0x40000000       @ clear expired, disable
    str     r2, [r1, #4]
    bx      lr

    .ltorg
