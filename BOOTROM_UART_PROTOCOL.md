# Anyka AK3918AV130 BootROM UART protocol

This documents the hidden UART download/boot shell recovered from
`ak3918av130-bootrom.bin`, how to reach it, and the exact wire protocols used
by its shell commands.

Related files in this directory:

- `ak3918_uart_loader.py` — auto-unlock, DDR init, payload download, run, read
- `ak3918_uart_unlock.py` — simple auto-unlock monitor / interactive bridge
- `extract_ddr_init.py` / `DDR_INIT_EXTRACTION.md` — DDR init extraction
- `hello.S` / `hello.bin` — minimal UART test payload
- `ddr_init.S` / `ddr_init.bin` — DDR2 init helper payload for AK3918AV130

## 1. Getting into the BootROM download mode

### UART connection

The BootROM shell talks on **UART0** at **115200 8N1** (no flow control).
On the test camera this appears on the host as `/dev/ttyACM0` through the
board USB-UART bridge.

UART0 hardware base on this SoC is `0x20130000`:

- TX/RX data register `+0x0c` (bits 23:16 on write, low 8 bits on read)
- status register `+0x18` (`bit31` TX busy; RX threshold/count in status)
- BootROM `putc` is `FUN_00000124`, `puts` is `FUN_00000140`

### Boot media selection and SD card boot

The BootROM contains both an SPI NOR flash boot path and an SD/MMC card boot
path:

- **SPI NOR path**: `FUN_00001084` -> `FUN_00000bcc` / `FUN_00000df8`,
  using the SPI controller at `0x20120000` and reading the Anyka header from
  SPI flash offset 0.
- **SD/MMC path**: `FUN_000010e8` -> `FUN_00004508` -> `FUN_00003d20`,
  using the MMC1/SD controller at `0x20108000`. It sends SD commands
  (CMD0, CMD2, CMD3, CMD7, CMD9, CMD13, ACMD41, CMD17/CMD18/CMD12), reads
  512-byte blocks, validates the same Anyka header magic, runs the header
  script, loads the payload and jumps to it.
- The path is selected by the reset strap sampled in `FUN_00000338`
  (`GPIO` register `0x2017002c`, bit `14` / mask `0x4000`). If the function
  returns 1 the SPI path (`0x60`/`FUN_00001084`) runs; if 0 the SD/MMC path
  (`0x68`/`FUN_000010e8`) runs.
- SD boot is raw-sector boot, not FAT: sector 0 must start with a valid Anyka
  boot header (same layout as SPI: magic at `+0x04`, load address at `+0x20`,
  DDR/register script at `+0x2c` ending in `0x88888888`, payload length/data
  following the header). No filesystem is parsed by the BootROM.
- On AK3918AV130 the SD/TF slot is on MMC1 at `0x20108000`. Other SoC families
  may have another MMC base or strap; inspect the corresponding BootROM in the
  same way.

### How the BootROM reaches the password gate

At reset the BootROM runs from internal ROM at address `0`:

1. It initializes clocks, UART, and checks the chip/OTP.
2. It selects and attempts the boot media path (SPI NOR or SD/MMC depending on
   the strap). If a valid Anyka header is present, it runs the DDR init script
   and jumps to the payload (usually U-Boot), so the BootROM shell is not
   reached.
3. If normal media boot fails/returns, it reaches the UART password gate
   (`FUN_00003aac`), which prints:

   ```text
   NbWait input passw...:
   ```

   (`Wait input passw...:` is the stable part to match; a leading `Nb` is
   printed during boot/init).
4. On this gate:
   - correct 3-character password -> prints `-> -> ->`, then enters
     `H322LS_UART_BOOT>#`
   - wrong password -> prints `wrong`
   - no input/timeout -> prints `Timout.`
   - after wrong/timeout the BootROM falls through to the USB/mass-storage
     boot shell `H322LS_Massboot>#` (`FUN_00002fa0`)

The datasheet boot strap is GPIO[0] sampled at reset:

- GPIO[0] = 0 for >1 s: boot from mass storage
- GPIO[0] = 0 for <1 s: boot from USB port
- GPIO[0] = 1: try SPI flash boot, then eMMC/NAND boot; fall back to mass
  storage if neither succeeds

To reliably get the UART password prompt, make the BootROM fall through to the
password gate. Depending on the board this means using its boot button/strap,
or temporarily preventing the SPI flash from booting during reset (for example
the common flash-pin/boot-fail trick) until the prompt appears. On the test
camera the prompt appears at power-on/reset when flash boot fails.

Start the monitor/loader **before** the reset, because the prompt only appears
once per boot and the BootROM waits only briefly for the password:

```bash
python3 ak3918_uart_loader.py send hello.bin --addr 0x48000000 --run \
    --unlock-timeout 60
```

Use `--unlock-timeout 0` to wait forever.

### Password

The password gate `FUN_00003aac` copies three 32-bit words from address
`0x4ef0` of the BootROM:

```text
0x4ef0: 0x0000006b 0x6b 0x6b
```

It reads three characters and compares each against the low byte of those
words, so the password is:

```text
kkk
```

It is case-sensitive, echoes each character, and does not require Enter.
Our loader sends it automatically and shows status on stderr.

If the password prompt was already printed before the port was opened (the
tty layer can flush pending input on open), the loader probes with `kkk\r`
after a short silence; this either unlocks the waiting password gate or
reprints the shell prompt if already unlocked.

## 2. UART boot shell

Prompt:

```text
H322LS_UART_BOOT>#
```

Line editing accepts up to 14 (`0xe`) characters, Backspace (`0x08`) erases,
and CR (`0x0d`) submits. The command table is at ROM `0x4e50`, each entry being
`char name[16]; void (*handler)(void)`:

| Command | Handler | Summary |
|---|---|---|
| `download` | `0x31d0` | raw length-prefixed payload write to memory |
| `go` | `0x3148` | jump to ARM address |
| `dump` | `0x3384` | human-readable hex dump of memory range |
| `setvalue` | `0x34c0` | write one 32-bit word |
| `usb` | `0x358c` | jump to massboot/USB path (`0x70` -> `FUN_2fa0`) |
| `draminit` | `0x3594` | raw register write pairs until `0x88888888` |
| `baudrate` | `0x3658` | switch UART to 115200 / 1 M / 2 M |
| `upload` | `0x37c0` | raw memory read back to host |

### Important UART input quirk

The shell line input routine (`FUN_00001684`) reads the bytes currently in
the UART FIFO as one packed word, but the shell only consumes the first byte
of that batch. Sending `download\r` in one fast write can therefore drop
characters (e.g. arrive as `downlod` -> `Err Comm`).

Send command and address lines **one character at a time** with a small delay
(current loader default: 10 ms; configurable with `--char-delay`). The raw
binary `download`/`upload` paths read exact 4-byte groups via `FUN_000016d4`
and do not have this line-editor issue.

## 3. Command wire protocols

### `download` — load payload into RAM

Handler `FUN_000031d0`.

1. Send `download\r` (slowly, char by char).
2. Shell prints `Input addr(0x80000000):`.
3. Send up to 8 **bare hex digits** + CR. Do not send `0x`; empty line uses
   default `0x80000000`. Example: `80000000\r` or `48000000\r`.
4. Shell prints address and `Select file:`.
5. Send a raw binary frame:

   ```text
   u32 little-endian  total_len = payload_len + 6
   u8  payload[payload_len]
   u16 little-endian  checksum = (sum(payload) & 0xffff)
   ```

   No ASCII/hex encoding, no file name. The BootROM reads `payload_len + 2`
   body bytes after the 4-byte header, stores the whole body at the target
   address (payload followed by the 2 checksum bytes), computes the 16-bit
   sum of the first `payload_len` bytes, and compares.
6. Shell prints:

   ```text
   Check...cs = XXXXXXXX
   Down OK!        (or Down Fail!)
   H322LS_UART_BOOT>#
   ```

The load address must be 4-byte aligned (BootROM checks/uses word writes).
Payload length can be arbitrary; the checksum is still appended/stored.

Suggested target memory:

- **`0x48000000`** — 8 KiB internal L2 SRAM, mirrored over 64 KiB. BootROM
  uses data/stack around `0x48001000`-`0x480014cc` on AV130, so low SRAM
  `0x48000000` is good for small helper/payloads.
- **`0x80000000`** — external DDR2, 64 MiB. BootROM does **not** initialize
  DDR automatically in UART boot mode; run the DDR init script first (see
  `DDR_INIT_EXTRACTION.md`).

### `go` — run code

Handler `FUN_00003148`.

1. Send `go\r`.
2. Shell prints `Input addr(0x80000000):`.
3. Send bare hex address + CR (e.g. `80000000\r` or `48000000\r`).

Shell restores its saved `lr` and branches to the address. A payload can
return to the shell with `bx lr`. Payloads must be ARM32 little-endian machine
code for this SoC (ARM926EJ-S / ARMv5TE).

Quirk: `go` checks `*(u32 *)0x21110000 != 0x20210715` before jumping; if the
value equals that magic it prints `u1`, delays, and resets instead of jumping.

### `upload` — read memory back

Handler `FUN_000037c0`.

1. Send `upload\r`.
2. Shell prints `Ready.\n`.
3. Send 8 raw bytes:

   ```text
   u32 little-endian address   (must be 4-byte aligned)
   u32 little-endian length    (must be 4-byte aligned)
   ```

4. BootROM transmits `length` raw bytes from memory, little-endian word
   order (i.e. plain byte stream as stored).
5. Shell then prints:

   ```text
   Upload 0xAAAAAAAA0xLLLLLLLL Byte finish\n\n
   H322LS_UART_BOOT>#
   ```

### `dump` — terminal hex dump

Handler `FUN_00003384`.

1. Prompts `Input start addr(0x80000000):`, send bare hex + CR.
2. Prompts `Input end addr(0x80000000):`, send bare hex + CR.
3. Prints a header (`   Adress ... 0 4 8 c`) and 32-bit words in hex, four
   per row, until end address inclusive. Useful for quick manual inspection,
   less convenient to parse than `upload`.

### `setvalue` — write one 32-bit word

Handler `FUN_000034c0`.

1. Prompts `Input addr(0xfffffff0):`, send bare hex + CR (empty keeps default).
2. Prompts `Input value(0xfffffff0):`, send bare hex + CR.
3. Writes `*(u32 *)addr = value`, prints `Addr 0x... value :0x...`.

### `draminit` — raw register write pairs

Handler `FUN_00003594`.

1. Send `draminit\r`; shell prints `Config -> init`.
2. Send raw little-endian 4-byte word pairs:

   ```text
   u32 address
   u32 value
   ...
   u32 0x88888888   (end)
   ```

3. For each normal pair it writes `*(u32 *)address = value` and prints
   `Addr & Val : ...`.
4. Address `0x77778888` is a special marker that consumes a value but skips
   the write (printed only).
5. End marker `0x88888888` prints `Init finish.` and returns to shell.

The shell `draminit` handler only supports simple pairs/markers. The flash
boot header script uses richer `0x666688xx` markers (delays, polls,
calibration). The extracted DDR helper payload calls the BootROM's header
script interpreter `FUN_000008dc` instead, so those markers run exactly as in
normal flash boot.

### `baudrate` — change UART speed

Handler `FUN_00003658`.

1. Send `baudrate\r`.
2. Shell prints:

   ```text
   Select baudrate:
      1. 115200.
      2. 1M.
      3. 2M.
   ```

3. Because of the FIFO read quirk, send the digit alone (`1`, `2`, or `3`),
   pause, then send CR (`\r`).
4. Shell echoes response at the old speed and switches divider:

   - `1` -> `: 115200\n`
   - `2` -> `: 1M\n` (1,000,000 baud, divider `0x0003000c`)
   - `3` -> `: 2M\n` (2,000,000 baud, divider `0x0001000e`)

5. Host must switch its serial port baud rate for subsequent shell traffic.

### `usb` — leave UART shell for massboot/USB path

Handler `FUN_0000358c` is `mov r0,#0x70; bx r0`, transferring to the massboot
entry that prints `H322LS_Massboot>#` (`FUN_00002fa0`).

## 4. Memory map / addresses relevant to download mode

| Address | Use |
|---|---|
| `0x00000000` | internal mask BootROM (code) |
| `0x08000000` | system controller (chip ID, PLLs, clocks, resets) |
| `0x20130000` | UART0 (BootROM console) |
| `0x21000000` | DDR2 controller |
| `0x48000000` | internal L2 SRAM, 8 KiB mirrored over 64 KiB (BootROM stack/data around `0x48001000`-`0x480014cc`) |
| `0x80000000` | external DDR2, 64 MiB (must be initialized first) |

## 5. Using the loader tools

### Send and run a payload

```bash
# Small payload in internal SRAM
python3 ak3918_uart_loader.py send hello.bin --addr 0x48000000 --run

# Payload in DDR: DDR init runs automatically for addresses >= 0x80000000
python3 ak3918_uart_loader.py send payload.bin --addr 0x80000000 --run
```

The loader:

- waits for `Wait input passw...:` or an existing `H322LS_UART_BOOT>#`
  (`--unlock-timeout`, default 60 s; `0` = forever)
- sends password `kkk`
- prints `[loader]` stage/progress messages on stderr
- feeds command/address lines char-by-char (`--char-delay`)
- downloads DDR helper when needed (`--ddr-init` / automatic for >= `0x80000000`)
- sends payload frame with checksum and verifies `Down OK!`
- optionally issues `go`

Useful options:

| Option | Meaning |
|---|---|
| `--no-unlock` | skip prompt detection, assume already at shell |
| `--quiet` / `-q` | hide raw BootROM transcript, keep loader status |
| `--speed auto` | default: 115200 up to 4 KiB, 1 M up to 64 KiB, 2 M above that; falls back to 115200 if a high-speed transfer reports `Down Fail!` |
| `--speed 115200` / `1m` / `2m` | force a specific transfer baud rate (restored to 115200 before `go`) |
| `--chunk-size`, `--chunk-delay` | throttle raw binary writes if needed |
| `--no-ddr-init` | skip automatic DDR reinit (needed for later chunks so earlier DDR contents survive) |
| `--ddr-helper FILE` | alternative extracted DDR helper for another SoC |

### Read memory

```bash
python3 ak3918_uart_loader.py read 0x80000000 0x100 out.bin
```

### Separate unlock monitor / interactive shell

```bash
python3 ak3918_uart_unlock.py
```

The monitor watches for the password prompt, sends `kkk`, and attaches the
terminal to `H322LS_UART_BOOT>#` until Ctrl-].

## 6. Minimal payload example

`hello.S` writes a string directly to UART0 and returns to the shell:

```asm
@ UART base 0x20130000
@ TX data at +0x0c (char << 16)
@ status at +0x18 (bit31 busy)
@ return with bx lr
```

Build:

```bash
arm-none-eabi-as -mcpu=arm926ej-s -o hello.o hello.S
arm-none-eabi-objcopy -O binary hello.o hello.bin
```

Run at SRAM:

```bash
python3 ak3918_uart_loader.py send hello.bin --addr 0x48000000 --run
```

Expected:

```text
Hello from AK3918 BootROM!
H322LS_UART_BOOT>#
```
