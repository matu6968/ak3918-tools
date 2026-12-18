#!/usr/bin/env python3
"""
Extract the Anyka flash-header DDR init script and turn it into a small
BootROM-callable SRAM payload.

Usage:
  python3 extract_ddr_init.py ak3918_spi_8mb.bin --out ddr_init

Outputs:
  <out>.S     ARM assembly payload (calls the BootROM script interpreter)
  <out>.bin   Raw binary payload, load into internal SRAM and run with go
  <out>_regs.txt  Human-readable decoded register script
"""

import argparse
import struct


MARKER_BASE = 0x66668800
MARKER_DELAY = 0x66668888
MARKER_WAIT_SET = 0x66668881
MARKER_WAIT_CLEAR = 0x66668880
MARKER_ROM_OP = 0x66668882
MARKER_CFG_87 = 0x66668887
MARKER_CFG_84 = 0x66668884
MARKER_CFG_85 = 0x66668885
MARKER_END = 0x88888888


def u32(data, off):
    return struct.unpack_from("<I", data, off)[0]


def parse_int(value):
    return int(value, 0)


def parse_script(data, offset):
    ops = []
    off = offset
    while off + 4 <= len(data):
        word = u32(data, off)
        off += 4
        if word == MARKER_END:
            ops.append(("end",))
            return ops, off
        if (word & 0xFFFFFF00) == MARKER_BASE:
            if word == MARKER_DELAY:
                val = u32(data, off)
                off += 4
                ops.append(("delay", val))
            elif word == MARKER_WAIT_SET:
                reg = u32(data, off)
                mask = u32(data, off + 4)
                off += 8
                ops.append(("wait_set", reg, mask))
            elif word == MARKER_WAIT_CLEAR:
                reg = u32(data, off)
                mask = u32(data, off + 4)
                off += 8
                ops.append(("wait_clear", reg, mask))
            elif word == MARKER_ROM_OP:
                val = u32(data, off)
                off += 4
                ops.append(("rom_op", val))
            elif word in (MARKER_CFG_87, MARKER_CFG_84, MARKER_CFG_85):
                val = u32(data, off)
                off += 4
                ops.append(("rom_cfg", word, val))
            else:
                raise ValueError(
                    f"unknown header script marker 0x{word:08x} at 0x{off - 4:x}"
                )
        else:
            val = u32(data, off)
            off += 4
            ops.append(("write", word, val))
    raise ValueError("script ended without 0x88888888 terminator")


def format_ops(ops):
    lines = []
    for op in ops:
        kind = op[0]
        if kind == "write":
            lines.append(f"0x{op[1]:08x} = 0x{op[2]:08x}")
        elif kind == "delay":
            lines.append(f"delay {op[1]}")
        elif kind == "wait_set":
            lines.append(
                f"wait until (0x{op[1]:08x} & 0x{op[2]:08x}) == 0x{op[2]:08x}"
            )
        elif kind == "wait_clear":
            lines.append(
                f"wait until (0x{op[1]:08x} & 0x{op[2] ^ 0xffffffff:08x}) == 0"
            )
        elif kind == "rom_op":
            b = op[1].to_bytes(4, "little")
            pairs = ", ".join(f"({x & 0xf},{x >> 4})" for x in b)
            lines.append(f"ROM calibration op 0x{op[1]:08x}: nibbles {pairs}")
        elif kind == "rom_cfg":
            lines.append(f"ROM config marker 0x{op[1]:08x}: 0x{op[2]:08x}")
        elif kind == "end":
            lines.append("end")
    return "\n".join(lines) + "\n"


def emit_assembly(script_words, interpreter, load_addr):
    lines = [
        "/* Auto-generated Anyka DDR init payload. */",
        ".syntax unified",
        ".arch armv5te",
        ".arm",
        "",
        ".global _start",
        "_start:",
        "    mov     r4, lr",
        "    adr     r0, ddr_script",
        f"    ldr     r1, =0x{interpreter:08x}      @ BootROM header-script interpreter",
        "    blx     r1",
        "    mov     lr, r4",
        "    bx      lr                  @ return to shell",
        "",
        "    .balign 4",
        "ddr_script:",
    ]
    for i in range(0, len(script_words), 4):
        chunk = script_words[i : i + 4]
        lines.append(
            "    .word " + ", ".join(f"0x{w:08x}" for w in chunk)
        )
    lines.append("    .ltorg")
    lines.append(f".equ PAYLOAD_LOAD_ADDR, 0x{load_addr:08x}")
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("flash", help="SPI flash dump containing the Anyka header")
    ap.add_argument("--header-offset", type=parse_int, default=0)
    ap.add_argument("--script-offset", type=parse_int, default=0x2C)
    ap.add_argument(
        "--interpreter",
        type=parse_int,
        default=0x8DC,
        help="BootROM script interpreter address (default: 0x8dc)",
    )
    ap.add_argument("--load-addr", type=parse_int, default=0x48000000)
    ap.add_argument("--out", default="ddr_init", help="output prefix")
    ap.add_argument(
        "--no-bin",
        action="store_true",
        help="do not run arm-none-eabi-as/objcopy, only emit .S/.txt",
    )
    args = ap.parse_args()

    data = open(args.flash, "rb").read()
    hdr = args.header_offset
    if hdr + 0x148 > len(data):
        raise SystemExit("flash image too small for Anyka header")

    magic = data[hdr + 4 : hdr + 0x0C].split(b"\0", 1)[0].decode(
        "ascii", "replace"
    )
    load_addr = u32(data, hdr + 0x20)
    print(f"header magic: {magic!r}")
    print(f"header load address field: 0x{load_addr:08x}")
    print(f"script offset: 0x{hdr + args.script_offset:x}")

    script_start = hdr + args.script_offset
    ops, script_end = parse_script(data, script_start)
    script = data[script_start:script_end]
    words = [
        struct.unpack_from("<I", script, i)[0]
        for i in range(0, len(script), 4)
    ]
    print(
        f"script: {len(script)} bytes, {len(ops)} operations, "
        f"ends at 0x{script_end:x}"
    )

    txt_name = args.out + "_regs.txt"
    with open(txt_name, "w") as f:
        f.write(f"Source: {args.flash} header@0x{hdr:x}, magic={magic}\n")
        f.write(format_ops(ops))
    print("wrote", txt_name)

    asm_name = args.out + ".S"
    with open(asm_name, "w") as f:
        f.write(emit_assembly(words, args.interpreter, args.load_addr))
    print("wrote", asm_name)

    if not args.no_bin:
        import subprocess

        obj_name = args.out + ".o"
        bin_name = args.out + ".bin"
        subprocess.run(
            ["arm-none-eabi-as", "-mcpu=arm926ej-s", "-o", obj_name, asm_name],
            check=True,
        )
        subprocess.run(
            ["arm-none-eabi-objcopy", "-O", "binary", obj_name, bin_name],
            check=True,
        )
        print("wrote", bin_name)


if __name__ == "__main__":
    main()
