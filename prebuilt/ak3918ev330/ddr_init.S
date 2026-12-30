/*
 * AK3918EV330 (AK3918EN080 V330L/V300S) DDR2 init helper.
 *
 * Header script recovered from EV330 dumps (magic ANYKAH3B):
 *   - PLL setup at SYSCTRL 0x08000004 (0x4143 -> apply 0x41000143)
 *   - DDRC timing / command writes
 *   - DDRC +0x24 = 0x81 starts init; poll bit 1 for done
 *
 * The trailing EV330 first-stage timer parameters (0xb4/0xbc/0xc4) are not
 * needed when returning to the BootROM shell.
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

    @ Give the watchdog the maximum timeout while this payload busy-runs.
    ldr     r1, =0x080000E4
    ldr     r2, =0x55FFFFFF
    str     r2, [r1]
    ldr     r1, =0x080000E8
    ldr     r2, =0xAA000003
    str     r2, [r1]

    ldr     r1, =0x21000014
    ldr     r2, =0x00000007
    str     r2, [r1]
    ldr     r1, =0x21000080
    ldr     r2, =0x00008890
    str     r2, [r1]

    ldr     r1, =0x08000004
    ldr     r2, =0x00004143
    str     r2, [r1]
    ldr     r0, =10
    bl      delay_us
    ldr     r1, =0x08000004
    ldr     r2, =0x41000143
    str     r2, [r1]
    ldr     r0, =10
    bl      delay_us

    ldr     r1, =0x21000078
    ldr     r2, =0x0001b2cb
    str     r2, [r1]
    ldr     r1, =0x21000004
    ldr     r2, =0x18b26634
    str     r2, [r1]
    ldr     r1, =0x21000008
    ldr     r2, =0x00146566
    str     r2, [r1]
    ldr     r1, =0x21000000
    ldr     r2, =0x00134db0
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
    ldr     r2, =0x02810042
    str     r2, [r1]
    ldr     r2, =0x02800f72
    str     r2, [r1]
    ldr     r2, =0x02a00400
    str     r2, [r1]
    ldr     r2, =0x02c00000
    str     r2, [r1]
    ldr     r2, =0x02c00000
    str     r2, [r1]
    ldr     r2, =0x02800e72
    str     r2, [r1]
    ldr     r0, =2
    bl      delay_us

    ldr     r1, =0x21000010
    ldr     r2, =0x028103c2
    str     r2, [r1]
    ldr     r2, =0x02810042
    str     r2, [r1]
    ldr     r2, =0x02f00000
    str     r2, [r1]
    ldr     r1, =0x2100000c
    ldr     r2, =0x000017df
    str     r2, [r1]
    ldr     r1, =0x21000020
    ldr     r2, =0x00000003
    str     r2, [r1]
    ldr     r0, =200
    bl      delay_us

    ldr     r1, =0x21000024
    ldr     r2, =0x00000081
    str     r2, [r1]
ddr_wait_done:
    ldr     r2, [r1]
    tst     r2, #0x00000002
    beq     ddr_wait_done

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
