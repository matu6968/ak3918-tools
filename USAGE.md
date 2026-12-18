# Usage guide

This is the practical command reference for:

- the AK3918AV130 BootROM UART shell (`H322LS_UART_BOOT>#`)
- `ak3918_uart_loader.py`
- `ak3918_uart_unlock.py`
- `extract_ddr_init.py` and the Makefile

See `BOOTROM_UART_PROTOCOL.md` for wire-level protocol details and
`DDR_INIT_EXTRACTION.md` for how the DDR init script is extracted.

## Quick start

Connect UART0 via the board USB-UART bridge (on the test camera:
`/dev/ttyACM0`), 115200 8N1.

The BootROM password is `kkk`. The loader handles entry automatically:

```bash
# Small payload in internal SRAM
python3 ak3918_uart_loader.py send hello.bin --addr 0x48000000 --run

# Payload in DDR2: initializes DDR automatically, then loads payload
python3 ak3918_uart_loader.py send hello.bin --addr 0x80000000 --run
```

Start the tool before resetting/power-cycling the camera so it can catch
`Wait input passw...:`. Use `--unlock-timeout 0` to wait indefinitely.

---

## BootROM shell commands

The shell command table has eight commands. All line input is case-sensitive,
up to 14 characters, Backspace erases, and CR (`\r`) submits.

Because of a UART FIFO quirk, send command/address lines **one character at a
time** (the loader uses a 10 ms `--char-delay`). Pasting a line quickly can
drop characters and produce `Err Comm`.

### `download` — load a binary payload into RAM

Prompts for a target address and then reads a raw length-prefixed binary frame
from the serial port. This is how code is loaded before `go`.

Interactive flow:

```text
H322LS_UART_BOOT>#download
Input addr(0x80000000):
```

Enter a bare hex address + CR, e.g. `80000000` or `48000000` (empty uses
`0x80000000`). The shell prints:

```text
A:0x80000000
Select file:
```

`Select file:` does **not** ask for a file name. It expects raw bytes:

```text
u32_le total_len = payload_len + 6
u8     payload[payload_len]
u16_le checksum  = sum(payload bytes) & 0xffff
```

Then the shell prints:

```text
Check...cs = XXXXXXXX
Down OK!          (or Down Fail!)
H322LS_UART_BOOT>#
```

What it does:

- stores the whole body (payload + 2 checksum bytes) at the target address
- checks the 16-bit byte sum of the first `payload_len` bytes
- returns to the shell whether it passed or failed

Notes:

- Target address should be 4-byte aligned.
- `0x48000000` is internal 8 KiB L2 SRAM; good for small payloads/helpers.
- `0x80000000` is external 64 MiB DDR2; run `draminit`/DDR helper first.
- Payload must be raw ARM32 little-endian code.

### `go` — jump to an address

Prompts for an address and branches to it:

```text
H322LS_UART_BOOT>#go
Input addr(0x80000000):
```

Enter bare hex + CR (empty = `0x80000000`). The shell branches to that address
and does not return unless your payload returns with `bx lr`.

What it does:

- jumps to ARM code at the given address
- preserves the shell return address in `lr`, so `bx lr` returns to
  `H322LS_UART_BOOT>#`
- checks `*(u32 *)0x21110000` against `0x20210715`; if equal it prints `u1`,
  delays and resets instead of jumping (not normally hit on AK3918AV130)

### `dump` — readable hex dump of memory

Prompts for start and end addresses:

```text
H322LS_UART_BOOT>#dump
Input start addr(0x80000000):
Input end addr(0x80000000):
```

What it does:

- prints a formatted table of 32-bit words from start to end inclusive
- four words per row, with the row address and columns for offsets `0`, `4`,
  `8`, `c`
- useful for a quick manual look at memory/registers
- less convenient to parse than `upload`

### `setvalue` — write one 32-bit word

Prompts for an address and a 32-bit value:

```text
H322LS_UART_BOOT>#setvalue
Input addr(0xfffffff0):
Input value(0xfffffff0):
```

What it does:

- writes `*(u32 *)address = value`
- prints the address and value back
- Enter on an empty prompt keeps the displayed default (`0xfffffff0`)
- useful for one-off register tweaks or memory patching

### `draminit` — raw register address/value pair stream

Prompts with `Config -> init` and then reads raw little-endian 4-byte pairs
until `0x88888888`:

```text
u32_le address
u32_le value
...
u32_le 0x88888888   (end)
```

What it does:

- normal pair: writes `*(u32 *)address = value` and prints `Addr & Val : ...`
- address `0x77778888`: consumes a value but skips the write (special marker)
- `0x88888888`: stops and prints `Init finish.`
- intended for host-supplied register init tables (DDR controller, clocks, etc.)

Important: the shell's `draminit` handler only understands plain pairs and
`0x77778888`. The flash-header DDR script also uses `0x666688xx` markers
(delays, polls, calibration). The extracted helper payload `ddr_init.bin`
calls the BootROM's header-script interpreter `FUN_000008dc`, so it runs the
full script correctly. Use `ak3918_uart_loader.py ddrinit` instead of feeding
that script directly to `draminit`.

### `baudrate` — change the UART baud rate

Prints a menu:

```text
Select baudrate:
   1. 115200.
   2. 1M.
   3. 2M.
```

Entering a choice:

- `1` -> 115200 baud, response `: 115200`
- `2` -> 1,000,000 baud, response `: 1M`
- `3` -> 2,000,000 baud, response `: 2M`

Because of the FIFO input quirk, send the digit alone, wait briefly, then send
CR. The response is printed at the old baud rate; the BootROM then switches
the UART. The host must switch its port baud rate for the next prompt.

The loader does this automatically with `--speed` (see below).

### `upload` — raw memory read back to host

Prints `Ready.\n`, then expects 8 raw bytes:

```text
u32_le address   (4-byte aligned)
u32_le length    (4-byte aligned)
```

What it does:

- transmits `length` raw bytes from memory, in address order
- prints `Upload 0x<address>0x<length> Byte finish` after the raw data
- returns to the shell prompt

Limitations:

- address and length must both be 4-byte aligned, otherwise prints
  `Must 4B align.` and returns
- no checksum is included
- useful for dumping memory to a file with the loader's `read` command

### `usb` — switch from UART shell to USB/massboot path

`usb` jumps to the massboot entry (`FUN_00002fa0`). It leaves the UART boot
shell and enters the USB/mass-storage shell:

```text
H322LS_Massboot>#
```

Use it when you want the USB download/mass-storage path. Returning to
`H322LS_UART_BOOT>#` normally requires a reset/re-entry.

### Password gate and Massboot fallback

At startup, if normal flash boot fails/returns, the BootROM prints:

```text
Wait input passw...:
```

- correct password `kkk` (without Enter) -> `-> -> ->` then
  `H322LS_UART_BOOT>#`
- wrong password -> `wrong`
- no input/timeout -> `Timout.`
- after wrong/timeout it falls through to `H322LS_Massboot>#` (same path as
  `usb`)

---

## `ak3918_uart_loader.py`

Handles waiting for the prompt, unlock, DDR setup, payload transfer with
progress, high-speed switching, and optional execution.

### `send FILE`

Download a raw binary file to RAM and optionally run it.

```bash
python3 ak3918_uart_loader.py send payload.bin --addr 0x80000000 --run
```

Options:

| Option | What it does |
|---|---|
| `--addr 0x...` | target load address (default `0x80000000`) |
| `--run` | issue `go` at the load address after `Down OK!` |
| `--run-time SECONDS` | how long to stream payload output after `go` before returning (default 2 s; returns early if shell prompt comes back) |
| `--speed auto\|115200\|1m\|2m` | transfer baud rate (default `auto`) |
| `--ddr-init` | force DDR init even for SRAM loads |
| `--no-ddr-init` | skip automatic DDR init for addresses `>= 0x80000000` (use for later chunks so earlier DDR data is preserved) |
| `--ddr-helper FILE` / `--ddr-payload FILE` | use a different DDR helper payload (for another SoC; default `ddr_init.bin`) |
| `--chunk-size N` | raw serial write chunk size (default 256) |
| `--chunk-delay SEC` | delay between raw write chunks (default 0) |
| `--char-delay SEC` | delay between command/address line characters (default 0.01) |
| `--unlock-timeout SEC` | prompt wait timeout (default 60; `0` = wait forever) |
| `--no-unlock` | assume the device is already at the BootROM shell |
| `-p/--port` | serial port (default `/dev/ttyACM0`) |
| `-b/--baudrate` | initial serial baud (default 115200) |
| `--password` | BootROM password (default `kkk`) |
| `-q/--quiet` | suppress raw BootROM transcript; `[loader]` status still shows |

Automatic behavior:

- For addresses `>= 0x80000000`, runs `ddr_init.bin` from SRAM first unless
  `--no-ddr-init` is given.
- `--speed auto` chooses:
  - up to 4 KiB -> 115200
  - up to 64 KiB -> 1 Mbaud
  - above 64 KiB -> 2 Mbaud
- If a high-speed download reports `Down Fail!`, it switches back to 115200
  and retries once.
- Restores 115200 before `go`.

### `read ADDR LENGTH [OUT]`

Read memory using BootROM `upload`.

```bash
python3 ak3918_uart_loader.py read 0x80000000 0x100 dump.bin
python3 ak3918_uart_loader.py read 0x80000000 0x100 > dump.bin
```

Address and length must be 4-byte aligned. Prints status to stderr; writes raw
bytes to `OUT` if given, otherwise stdout. Does not auto-init DDR; use
`--ddr-init` if needed so it does not reinitialize DDR and erase data before
reading.

### `ddrinit`

Run the extracted DDR init helper from internal SRAM:

```bash
python3 ak3918_uart_loader.py ddrinit
python3 ak3918_uart_loader.py ddrinit --ddr-helper other_soc_ddr.bin
```

Use once per boot before loading data at `0x80000000`. The helper calls the
BootROM flash-header script interpreter and initializes the 64 MiB DDR2 range.

### Common loader status messages

Status lines are emitted on stderr as `[loader] ...`:

- `Waiting for BootROM prompt or shell ...`
- `BootROM password prompt detected -> sending unlock key`
- `BootROM unlocked -> H322LS_UART_BOOT shell ready`
- `BootROM shell already active`
- `Preparing download: N payload bytes to 0x...`
- `Uploading payload to 0x...: N bytes (... framed, checksum 0x...)`
- `Checksum verified -> Down OK!` / `Checksum mismatch -> Down Fail!`
- `DDR2 init helper loaded -> running register script from SRAM`
- `Jumping to payload at 0x...`
- `Payload returned to BootROM shell`

### Typical failure messages

| Message | Meaning / fix |
|---|---|
| `timeout waiting for [b'Input addr(0x80000000):']` | command line arrived corrupted; increase `--char-delay` (e.g. `0.02`) |
| `Err Comm` | shell received an unknown/mangled command; same FIFO line quirk |
| `Down Fail!` at `0x80000000` | DDR not initialized; use default auto-init or `ddrinit` |
| `Down Fail!` at high speed | loader falls back to 115200 automatically; if forced, use `--speed 115200` |
| `timed out` waiting for password/shell | camera did not enter BootROM fallback, or tool started after the prompt; start tool before reset, use `--unlock-timeout 0` |
| `Must 4B align.` from `upload` | address and/or length not divisible by 4 |

---

## `ak3918_uart_unlock.py`

Simple monitor/interactive bridge:

```bash
python3 ak3918_uart_unlock.py
```

Watches for `Wait input passw...:`, sends `kkk`, and then attaches stdin/stdout
to the BootROM shell. Press Ctrl-] to exit. Useful when you want to type shell
commands manually. It does not do DDR init or payload framing.

---

## `extract_ddr_init.py`

Extracts the DDR register script from any Anyka flash header and builds an SRAM
helper payload:

```bash
python3 extract_ddr_init.py ak3918_spi_8mb.bin --out ddr_init
```

Outputs:

- `ddr_init_regs.txt` — decoded writes/delays/polls/calibration
- `ddr_init.S` — ARM helper source
- `ddr_init.bin` — raw helper payload

Options:

| Option | Meaning |
|---|---|
| `--header-offset 0x...` | header location in flash dump |
| `--script-offset 0x2c` | script offset within header |
| `--interpreter 0x8dc` | BootROM script interpreter address for the target SoC |
| `--load-addr` | intended SRAM load address (recorded in source/equations) |
| `--out PREFIX` | output prefix |
| `--no-bin` | emit only `.S` and `_regs.txt` |

See `DDR_INIT_EXTRACTION.md` for finding the interpreter on another SoC.

---

## Makefile

```bash
make            # builds hello.bin and ddr_init.bin
make clean      # removes build artifacts
make regen-ddr  # re-extract DDR script from ak3918_spi_8mb.bin, then build
```

Toolchain defaults:

- `arm-none-eabi-as`
- `arm-none-eabi-objcopy`
- `python3`

Override `FLASH=` or `ASFLAGS=` on the command line if needed.
