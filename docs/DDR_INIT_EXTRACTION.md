# Extracting and running Anyka DDR init scripts

The AK39xx mask BootROM does not initialize external DDR in UART/USB download
mode. Normal SPI boot instead gets the DDR register setup from a script in the
first 512-byte flash header. The same script can be extracted and executed
from the UART boot shell.

## Where the script lives

An Anyka boot header is at the start of the SPI NOR image (or at the header
offset in a larger flash dump):

| Header offset | Meaning |
|---|---|
| `+0x00` | ARM branch instruction |
| `+0x04` | Magic string, e.g. `AKH322LS`, `AKH322L`, `ANYKA322`, `ANYKAH3B`, `AKSH_240` |
| `+0x0C` | Payload/header fields (varies by SoC/header generation) |
| `+0x20` | Load address, e.g. `0x80DFFC00` for AK3918AV130 U-Boot or `0x48000000` for EV330 first stage |
| `+0x2C` | DDR/register init script table, terminated by `0x88888888` |

On the AK3918AV130 test image, the header is at offset `0` of
`ak3918_spi_8mb.bin` and the script runs from `0x2c` to `0x148` (284 bytes).
The magic is `AKH322LS` and the header load field is `0x80DFFC00`.

Different Anyka SoCs/header generations use different magic strings and DDR
controller values, but the script table and marker format are reused by the
BootROM script interpreter.

## Script table format

The table is a stream of little-endian 32-bit words, not always simple
address/value pairs:

| Words | Meaning |
|---|---|
| `<addr> <value>` | `*(u32 *)addr = value` |
| `0x66668888 <delay>` | wait/delay (via BootROM timer routine) |
| `0x66668881 <reg> <mask>` | wait until `(*(u32 *)reg & mask) == mask` |
| `0x66668880 <reg> <mask>` | wait until `(*(u32 *)reg & ~mask) == 0` |
| `0x66668882 <value>` | ROM calibration operation; four nibble pairs are tried |
| `0x66668887 <value>` | ROM config marker (stored in BootROM global) |
| `0x66668884 <value>` | ROM config marker (stored in BootROM global) |
| `0x66668885 <value>` | Conditional ROM config operation |
| `0x88888888` | end of script |

Decoded AK3918AV130 script:

```text
0x21000018 = 0x191d1f11
0x2100001c = 0xff7f3f10
0x21000014 = 0x00df3111
0x08000004 = 0x40000027
delay 10
0x21000078 = 0x404000a5
0x2100007c = 0x004000a5
0x21000004 = 0x1b95663d
0x21000008 = 0x00144468
0x21000000 = 0x00134db0
0x21000098 = 0x9c9c3800
0x2100009c = 0x00080806
wait until (0x210000a4 & 0x00010000) == 0x00010000
0x21000010 = 0x02000000
0x21000010 = 0x02f00000
0x21000010 = 0x02a00400
0x21000010 = 0x02820000
0x21000010 = 0x02830000
0x21000010 = 0x02810042
0x21000010 = 0x02800f72
0x21000010 = 0x02a00400
0x21000010 = 0x02c00000
0x21000010 = 0x02c00000
0x21000010 = 0x02800e72
delay 2
0x21000010 = 0x028103c2
0x21000010 = 0x02810042
0x21000010 = 0x02f00000
0x2100000c = 0x00001ce1
delay 50
0x21000084 = 0x88900c08
0x21000024 = 0x00000001
ROM calibration op 0x54535150: nibbles (0,5), (1,5), (3,5), (4,5)
wait until (0x21000024 & 0x00000004) == 0
end
```

## Finding the BootROM interpreter on another SoC

The flash BootROM contains a small interpreter for this script table. Usually
it is easiest to call that interpreter from an SRAM helper payload instead of
reimplementing all markers.

For AK3918AV130:

- Interpreter function: `FUN_000008dc` at ROM address `0x8dc`.
- Marker constants live in a literal pool at `0xb38`-`0xb54`:
  `0x66668800` base, `0x66668881`, `0x66668880`, `0x66668882`,
  `0x66668887`, `0x66668884`, `0x66668885`, `0x88888888`.
- The interpreter takes the script pointer in `r0`, walks it, performs writes
  and marker operations, and returns when it sees `0x88888888`.

To locate the equivalent function on a different Anyka BootROM:

1. Open the BootROM in Ghidra or grep the binary for the little-endian bytes
   of `0x66668888`: `88 88 66 66`.
2. Check nearby constants for `0x66668881`, `0x66668880`, `0x66668882`, and
   `0x88888888`; these are typically in one literal pool.
3. Find xrefs to those literals. The function that compares
   `(word & 0xffffff00) == 0x66668800`, indexes a script word array, and
   switches on the markers is the script interpreter.
4. Use its entry address for the `--interpreter` argument. The helper payload
   calls the function with `r0 = &script_table`.

If the interpreter needs particular BootROM globals that are not initialized
when entering via the UART shell, inspect its prologue/xrefs; on AV130 calling
it directly from the shell works because the same ROM data area is already
initialized at reset.

## Extract and build the helper

The reusable extractor is `extract_ddr_init.py`:

```bash
python3 extract_ddr_init.py ak3918_spi_8mb.bin --out ddr_init
```

Outputs:

- `ddr_init_regs.txt` — decoded register/marker list
- `ddr_init.S` — ARM source for the SRAM helper payload
- `ddr_init.bin` — raw helper payload

Arguments for other dumps/SoCs:

```bash
python3 extract_ddr_init.py other_flash.bin \
    --header-offset 0x0 \
    --script-offset 0x2c \
    --interpreter 0x8dc \
    --load-addr 0x48000000 \
    --out other_ddr_init
```

Then use the extracted helper with the loader:

```bash
# Initialize DDR on the target BootROM using the new helper
python3 ak3918_uart_loader.py ddrinit --ddr-helper other_ddr_init.bin

# Or combine init + payload load
python3 ak3918_uart_loader.py send payload.bin \
    --addr 0x80000000 --ddr-helper other_ddr_init.bin --run
```

The loader's `--ddr-helper` selects the payload used by `ddrinit` and by the
automatic DDR init for addresses `>= 0x80000000`.

## Helper payload design

The generated payload is position-independent and does:

```asm
_start:
    mov     r4, lr          @ preserve shell return address
    adr     r0, ddr_script  @ argument: pointer to script table
    ldr     r1, =<interpreter>
    blx     r1              @ run BootROM script interpreter
    mov     lr, r4
    bx      lr              @ return to H322LS_UART_BOOT>#
```

Load it in internal SRAM, not in uninitialized DDR. On AK39xx L2 memory is
`0x48000000` (8 KiB, mirrored over 64 KiB). On AK3918AV130 the BootROM uses
global/stack data around `0x48001000`-`0x480014cc`, so a small payload at
`0x48000000` is safe. On another SoC, check the initial stack pointer literal
and RAM map and choose an unused SRAM address; pass that address with
`--addr` when running the loader if it is not `0x48000000`.

## Fallback if no usable ROM interpreter exists

If a different SoC's ROM interpreter cannot be called safely from the shell,
translate the script operations into host-side actions:

- Normal writes: send through the shell `draminit` command as `<addr> <value>`
  raw little-endian word pairs, ending with `0x88888888`; or use `setvalue`.
- Delays: split the write list, end one `draminit` block, sleep on the host,
  then send the next block.
- `wait_set`/`wait_clear`: read the register using `upload`/`dump` in a host
  polling loop between blocks.
- `0x66668882` calibration: emulate the nibble loop by writing the DDR
  controller drive registers (see the ROM function named by the interpreter
  xrefs, e.g. `FUN_00000824` on AV130), triggering init, and waiting for the
  status bits.
- Alternatively, include the equivalent register-write loop directly in a
  small ARM helper payload; it can run from SRAM without needing the ROM
  interpreter.

## Verification

After running `ddrinit`, load the hello payload at the actual DDR base
(`0x80000000` on AK39xx):

```bash
python3 ak3918_uart_loader.py send hello.bin --addr 0x80000000 --run
```

A working DDR setup gives `Checksum verified -> Down OK!` and the hello
message. To verify the whole memory range, write a small pattern near the top
of DDR (e.g. `0x83ffff00` for 64 MiB) and read it back:

```bash
python3 ak3918_uart_loader.py send pattern.bin --addr 0x83ffff00 --no-ddr-init
python3 ak3918_uart_loader.py read 0x83ffff00 0x100 pattern_read.bin --no-ddr-init
```
