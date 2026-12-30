#!/usr/bin/env python3
"""
Payload sender for the Anyka AK3918AV130 BootROM UART shell.

BootROM shell protocol recovered from ak3918av130-bootrom.bin:

  download (FUN_000031d0):
    1. shell asks: "Input addr(0x80000000):"
       Enter up to 8 bare hex digits + CR (empty line = 0x80000000).
    2. shell prints "A:0x........" and "Select file:".
    3. Send a raw little-endian frame (NO ASCII encoding):
          u32 total_len          = payload_len + 6
          u8  payload[payload_len]
          u16 checksum           = sum(payload) & 0xffff  (little endian)
       BootROM reads payload_len+2 bytes after the header, computes the
       checksum over the first payload_len bytes, and prints
       "Down OK!" or "Down Fail!".
       Both payload and the 2-byte checksum are written at target addr.

  go (FUN_00003148):
    1. asks "Input addr(0x80000000):"
    2. jumps to that address (payload can return to shell with "bx lr").

  upload (FUN_000037c0):
    1. prints "Ready.\n"
    2. expects raw u32 address, u32 length (both 4-byte aligned)
    3. sends length raw bytes from memory (little-endian words)
    4. prints "Upload 0x<addr>0x<len> Byte finish".

  baudrate:
    1/2/3 select 115200 / 1M / 2M baud.

Examples:
  python3 ak3918_uart_loader.py send payload.bin --addr 0x80000000 --run
  python3 ak3918_uart_loader.py send payload.bin --run --speed 2m
  python3 ak3918_uart_loader.py read 0x80000000 0x100 dump.bin
"""

import argparse
import errno
import os
import re
import select
import struct
import sys
import time

try:
    import serial
except ImportError:
    sys.exit("pyserial is required: python3 -m pip install pyserial")

PROMPT = b"Wait input passw"
# Different AK3918 BootROM variants use different prefixes but all end in
# UART_BOOT># (H322LS, SunH3B, SUNDANCEH3B, ...).
SHELL_PROMPT = b"UART_BOOT>#"
MASSBOOT_PROMPT = b"Massboot>#"
PASSWORD_OK = b"-> -> ->"
PASSWORD_WRONG = b"wrong"
PASSWORD_TIMEOUT = b"Timout"
# AV130 prints "Input addr(0x80000000):"; other variants (e.g. AK3918EN080)
# insert a command word such as "Input down addr(0x80000000):" or
# "Input go addr(0x80000000):".
INPUT_ADDR_PROMPT = re.compile(
    rb"Input[^\r\n:]*addr\s*\(0x[0-9A-Fa-f]+\):"
)
SELECT_FILE = b"Select file:"
DOWN_OK = b"Down OK!"
DOWN_FAIL = b"Down Fail!"


class BootROMError(RuntimeError):
    pass


def status(message):
    sys.stdout.flush()
    sys.stderr.write(f"\n[loader] {message}\n")
    sys.stderr.flush()


class BootROM:
    def __init__(self, port, baud=115200, password=b"kkk", char_delay=0.01):
        self.ser = serial.Serial(
            port,
            baud,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0,
            write_timeout=None,
        )
        self.password = password
        self.rx = bytearray()
        self.char_delay = char_delay

    def close(self):
        self.ser.close()

    def _echo(self, data, echo):
        if echo and data:
            echo(data)

    def _read_available(self, timeout):
        r, _, _ = select.select([self.ser.fileno()], [], [], timeout)
        if not r:
            return 0
        try:
            data = os.read(self.ser.fileno(), 4096)
        except BlockingIOError:
            # Spurious wakeup / race with another reader on a non-blocking fd.
            return 0
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return 0
            raise
        if data:
            self.rx.extend(data)
        return len(data)

    def _find_token(self, tok):
        if isinstance(tok, (bytes, bytearray)):
            idx = self.rx.find(tok)
            if idx == -1:
                return None
            return bytes(tok), idx + len(tok)
        match = tok.search(self.rx)
        if match is None:
            return None
        return match.group(0), match.end()

    def wait_for(self, tokens, timeout, echo=None):
        deadline = time.monotonic() + timeout
        while True:
            for tok in tokens:
                found = self._find_token(tok)
                if found is not None:
                    matched, end = found
                    out = bytes(self.rx[:end])
                    del self.rx[:end]
                    self._echo(out, echo)
                    return matched, out
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                out = bytes(self.rx)
                self.rx.clear()
                self._echo(out, echo)
                tail = out[-300:]
                raise BootROMError(
                    f"timeout waiting for {tokens!r}; received {tail!r}"
                )
            self._read_available(min(remaining, 0.05))

    def wait_for_settle(self, tokens, timeout, quiet=0.12, echo=None):
        """Wait for one of tokens, or for unknown prompt output to go quiet."""
        deadline = time.monotonic() + timeout
        saw_activity = bool(self.rx)
        last_rx = time.monotonic()
        while True:
            for tok in tokens:
                found = self._find_token(tok)
                if found is not None:
                    matched, end = found
                    out = bytes(self.rx[:end])
                    del self.rx[:end]
                    self._echo(out, echo)
                    return matched, out
            now = time.monotonic()
            if saw_activity and now - last_rx >= quiet:
                out = bytes(self.rx)
                self.rx.clear()
                self._echo(out, echo)
                return None, out
            if now >= deadline:
                out = bytes(self.rx)
                self.rx.clear()
                self._echo(out, echo)
                return None, out
            got = self._read_available(min(deadline - now, 0.03))
            if got:
                saw_activity = True
                last_rx = time.monotonic()

    def read_exact(self, length, timeout):
        buf = bytearray()
        deadline = time.monotonic() + timeout
        if self.rx:
            take = min(length, len(self.rx))
            buf.extend(self.rx[:take])
            del self.rx[:take]
        while len(buf) < length:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BootROMError(
                    f"timeout reading {length} bytes; got {len(buf)}"
                )
            self._read_available(min(remaining, 0.05))
            if self.rx:
                take = min(length - len(buf), len(self.rx))
                buf.extend(self.rx[:take])
                del self.rx[:take]
        return bytes(buf)

    def write(
        self,
        data,
        chunk_size=0,
        chunk_delay=0.0,
        echo=None,
        progress=None,
    ):
        total = len(data)
        if chunk_size <= 0 or chunk_size >= total:
            self.ser.write(data)
            self.ser.flush()
            if progress:
                progress(total, total)
            self._echo(data, echo)
            return
        last_update = 0.0
        for offset in range(0, total, chunk_size):
            self.ser.write(data[offset : offset + chunk_size])
            self.ser.flush()
            if chunk_delay:
                time.sleep(chunk_delay)
            sent = min(offset + chunk_size, total)
            now = time.monotonic()
            if progress and (sent >= total or now - last_update >= 0.1):
                progress(sent, total)
                last_update = now
        self._echo(data, echo)

    def unlock(self, timeout=60.0, echo=None):
        if timeout > 0:
            status(
                f"Waiting for BootROM prompt or shell on {self.ser.port} "
                f"(timeout {timeout:g}s)..."
            )
        else:
            status(f"Waiting for BootROM prompt or shell on {self.ser.port}...")
        start = time.monotonic()
        nudged_shell = False
        while timeout <= 0 or time.monotonic() - start < timeout:
            if SHELL_PROMPT in self.rx:
                self.wait_for([SHELL_PROMPT], 0, echo=echo)
                status("BootROM shell already active")
                return
            if MASSBOOT_PROMPT in self.rx:
                self.wait_for([MASSBOOT_PROMPT], 0, echo=echo)
                raise BootROMError(
                    "device is at the massboot shell, not the UART boot shell "
                    "(password gate already timed out; reset the camera and retry)"
                )
            if PROMPT in self.rx:
                self._answer_password(echo)
                return
            got = self._read_available(0.05)
            if not got and not nudged_shell and time.monotonic() - start > 0.7:
                # Input already queued before we opened the port may have been
                # flushed by the tty layer. If the device is already sitting at
                # the password prompt, sending "kkk\r" unlocks it. If it is
                # already at the unlocked shell, that becomes an unknown
                # command ("Err Comm") followed by a fresh shell prompt.
                status("No boot output yet; sending unlock probe")
                self._write_slow(self.password + b"\r")
                nudged_shell = True
        raise BootROMError(
            "did not see password prompt or boot shell prompt "
            "(start the script before reset, or power-cycle the camera)"
        )

    def _write_slow(self, data, echo=None):
        # The BootROM input routines can drop bytes when several arrive in one
        # UART FIFO batch, so feed short interactive input one byte at a time.
        if isinstance(data, str):
            data = data.encode()
        for b in data:
            self.ser.write(bytes([b]))
            self.ser.flush()
            if self.char_delay:
                time.sleep(self.char_delay)
        self._echo(data, echo)

    def _answer_password(self, echo):
        status("BootROM password prompt detected -> sending unlock key")
        self.wait_for([PROMPT], 0, echo=echo)
        # Send the password slowly as well: some variants (e.g. AK3918EN080)
        # drop characters if all three bytes arrive in a single FIFO batch.
        self._write_slow(self.password)
        tok, _ = self.wait_for(
            [SHELL_PROMPT, PASSWORD_OK, PASSWORD_WRONG, PASSWORD_TIMEOUT],
            timeout=3.0,
            echo=echo,
        )
        if tok in (PASSWORD_WRONG, PASSWORD_TIMEOUT):
            raise BootROMError(f"BootROM rejected password: {tok.decode()}")
        if tok == PASSWORD_OK:
            self.wait_for([SHELL_PROMPT], timeout=3.0, echo=echo)
        status("BootROM unlocked -> UART_BOOT shell ready")

    def send_line(self, line, echo=None):
        if isinstance(line, str):
            line = line.encode()
        # The BootROM line input routine only consumes the first byte of each
        # UART FIFO batch, so feed command/address lines one byte at a time.
        self._write_slow(line + b"\r", echo)

    def download(
        self,
        addr,
        payload,
        echo=None,
        chunk_size=256,
        chunk_delay=0.0,
        response_timeout=None,
    ):
        if addr & 3:
            raise ValueError("load address must be 4-byte aligned")
        if addr < 0 or addr > 0xFFFFFFFF:
            raise ValueError("address must be 32-bit")

        payload = bytes(payload)
        status(
            f"Preparing download: {len(payload)} payload bytes to 0x{addr:08x}"
        )
        self.send_line("download", echo)
        self.wait_for([INPUT_ADDR_PROMPT], timeout=2.0, echo=echo)
        self.send_line(f"{addr:08x}", echo)
        # AV130 prints "Select file:". Other BootROM revisions may print a
        # different file prompt; in that case wait for its output to settle
        # before starting the raw frame.
        self.wait_for_settle([SELECT_FILE], timeout=2.0, echo=echo)

        checksum = sum(payload) & 0xFFFF
        total_len = len(payload) + 6
        frame = (
            struct.pack("<I", total_len)
            + payload
            + struct.pack("<H", checksum)
        )
        if response_timeout is None:
            # Stem the timeout from wire time plus margin.
            wire_time = len(frame) * 10.0 / max(1, self.ser.baudrate)
            response_timeout = max(3.0, wire_time * 2.0)

        status(
            f"Uploading payload to 0x{addr:08x}: {len(payload)} bytes "
            f"({len(frame)} bytes framed, checksum 0x{checksum:04x})"
        )

        def show_progress(sent, total):
            if len(payload) > 1024:
                pct = (sent * 100) // total
                sys.stderr.write(
                    f"\r[loader] Uploading {sent}/{total} bytes ({pct}%)"
                )
                if sent >= total:
                    sys.stderr.write("\n")
                sys.stderr.flush()

        self.write(
            frame,
            chunk_size=chunk_size,
            chunk_delay=chunk_delay,
            progress=show_progress,
        )
        tok, _ = self.wait_for(
            [DOWN_OK, DOWN_FAIL], timeout=response_timeout, echo=echo
        )
        ok = tok == DOWN_OK
        if ok:
            status(f"Checksum verified -> Down OK! ({len(payload)} bytes loaded)")
        else:
            status("Checksum mismatch -> Down Fail!")
        self.wait_for([SHELL_PROMPT], timeout=3.0, echo=echo)
        return ok

    def go(self, addr, echo=None, run_time=2.0):
        if addr & 3:
            raise ValueError("jump address must be 4-byte aligned")
        status(f"Jumping to payload at 0x{addr:08x}")
        self.send_line("go", echo)
        self.wait_for([INPUT_ADDR_PROMPT], timeout=2.0, echo=echo)
        self.send_line(f"{addr:08x}", echo)

        if run_time <= 0:
            return
        deadline = time.monotonic() + run_time
        while time.monotonic() < deadline:
            self._read_available(min(0.05, max(0.0, deadline - time.monotonic())))
            if SHELL_PROMPT in self.rx:
                out = bytes(self.rx)
                self.rx.clear()
                self._echo(out, echo)
                status("Payload returned to BootROM shell")
                return
            # Stream output while keeping enough tail to match a prompt that
            # arrives split across serial reads.
            keep = len(SHELL_PROMPT) - 1
            if len(self.rx) > keep:
                out = bytes(self.rx[:-keep])
                del self.rx[:-keep]
                self._echo(out, echo)
        if self.rx:
            out = bytes(self.rx)
            self.rx.clear()
            self._echo(out, echo)

    def upload(self, addr, length, echo=None, timeout=None):
        if addr & 3 or length & 3:
            raise ValueError("address and length must be 4-byte aligned")
        if length == 0:
            return b""
        status(f"Reading {length} bytes from 0x{addr:08x} via upload")
        self.send_line("upload", echo)
        self.wait_for([b"Ready.\n"], timeout=2.0, echo=echo)
        self.write(struct.pack("<II", addr, length))
        if timeout is None:
            wire_time = length * 10.0 / max(1, self.ser.baudrate)
            timeout = max(3.0, wire_time * 2.0)
        data = self.read_exact(length, timeout)
        self.wait_for([b"Byte finish\n\n"], timeout=timeout, echo=echo)
        self.wait_for([SHELL_PROMPT], timeout=3.0, echo=echo)
        status(f"Read complete: {length} bytes from 0x{addr:08x}")
        return data

    def set_speed(self, mode, echo=None):
        """mode: '115200', '1m', or '2m'."""
        choices = {
            "115200": (1, 115200, b": 115200\n"),
            "1m": (2, 1000000, b": 1M\n"),
            "2m": (3, 2000000, b": 2M\n"),
        }
        choice, new_baud, response = choices[mode.lower()]
        if self.ser.baudrate == new_baud:
            return new_baud

        status(f"Switching UART to {new_baud} baud")
        self.send_line("baudrate", echo)
        self.wait_for([b"   3. 2M.\n"], timeout=2.0, echo=echo)
        # BootROM first reads available bytes as one chunk, then waits for CR
        # in a second read, so send the digit alone, pause, then send CR.
        self.ser.write(str(choice).encode())
        self.ser.flush()
        time.sleep(0.08)
        if echo:
            echo(str(choice).encode())
        self.ser.write(b"\r")
        self.ser.flush()
        if echo:
            echo(b"\r")
        tok, _ = self.wait_for(
            [response, b"err1\n", b"err2\n"], timeout=2.0, echo=echo
        )
        if tok != response:
            raise BootROMError("baudrate selection failed")
        self.ser.baudrate = new_baud
        self.ser.reset_input_buffer()
        self.rx.clear()
        time.sleep(0.03)
        # Confirm the shell prompt at the new speed.
        self.ser.write(b"\r")
        self.ser.flush()
        self.wait_for([SHELL_PROMPT], timeout=2.0, echo=echo)
        status(f"UART speed set to {new_baud} baud")
        return new_baud


def parse_int(value):
    try:
        return int(value, 0)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer: {value}")


def common_args(parser):
    parser.add_argument("-p", "--port", default="/dev/ttyACM0")
    parser.add_argument("-b", "--baudrate", type=int, default=115200)
    parser.add_argument("--password", default="kkk")
    parser.add_argument("-q", "--quiet", action="store_true")
    parser.add_argument(
        "--unlock-timeout",
        type=float,
        default=60.0,
        help="seconds to wait for boot shell/password prompt; 0 waits forever (default: 60)",
    )
    parser.add_argument(
        "--no-unlock",
        dest="unlock",
        action="store_false",
        help="assume the device is already at the BootROM shell",
    )
    parser.add_argument(
        "--ddr-init",
        action="store_true",
        help="force DDR2 initialization even for low load addresses",
    )
    parser.add_argument(
        "--no-ddr-init",
        action="store_true",
        help="do not auto-initialize DDR2 for addresses >= 0x80000000",
    )
    parser.add_argument(
        "--ddr-helper",
        "--ddr-payload",
        dest="ddr_helper",
        default=None,
        help=(
            "DDR init helper payload to use instead of the default ddr_init.bin "
            "(alias: --ddr-payload)"
        ),
    )
    parser.add_argument(
        "--speed",
        choices=["auto", "115200", "1m", "2m"],
        default="auto",
        help=(
            "BootROM UART speed during transfer: auto (115200 small, 1M "
            "medium, 2M large), 115200, 1m, or 2m (restored before go)"
        ),
    )
    parser.add_argument(
        "--chunk-size", type=int, default=256, help="serial write chunk size"
    )
    parser.add_argument(
        "--chunk-delay",
        type=float,
        default=0.0,
        help="delay in seconds between write chunks",
    )
    parser.add_argument(
        "--char-delay",
        type=float,
        default=0.01,
        help="delay in seconds between characters of command/address lines (default: 0.01)",
    )


def should_init_ddr(args, addr):
    if args.no_ddr_init:
        return False
    if args.ddr_init:
        return True
    return addr >= 0x80000000


def choose_speed(mode, size):
    if mode != "auto":
        return mode
    if size <= 4096:
        return "115200"
    if size <= 65536:
        return "1m"
    return "2m"


def run_ddr_init(dev, echo, args):
    helper = args.ddr_helper or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "ddr_init.bin"
    )
    if not os.path.exists(helper):
        raise BootROMError(f"DDR init payload not found: {helper}")
    status(f"Using DDR init payload: {helper}")
    with open(helper, "rb") as f:
        payload = f.read()
    ok = dev.download(
        0x48000000,
        payload,
        echo=echo,
        chunk_size=args.chunk_size,
        chunk_delay=args.chunk_delay,
    )
    if not ok:
        raise BootROMError("DDR init helper download failed")
    status("DDR2 init helper loaded -> running register script from SRAM")
    dev.go(0x48000000, echo=echo, run_time=30.0)
    status("DDR2 initialization complete (64 MiB at 0x80000000)")


def cmd_send(args):
    with open(args.file, "rb") as f:
        payload = f.read()
    if len(payload) == 0:
        sys.exit("payload file is empty")
    if len(payload) + 6 > 0xFFFFFFFF:
        sys.exit("payload too large")

    echo = None if args.quiet else (lambda data: sys.stdout.buffer.write(data) or sys.stdout.buffer.flush())
    dev = BootROM(
        args.port, args.baudrate, args.password.encode(), char_delay=args.char_delay
    )
    try:
        if args.unlock:
            dev.unlock(timeout=args.unlock_timeout, echo=echo)
        if should_init_ddr(args, args.addr):
            run_ddr_init(dev, echo, args)
        speed = choose_speed(args.speed, len(payload))
        if speed != "115200":
            status(
                f"Payload is {len(payload)} bytes -> using {speed} baud transfer"
            )
            dev.set_speed(speed, echo=echo)
        ok = dev.download(
            args.addr,
            payload,
            echo=echo,
            chunk_size=args.chunk_size,
            chunk_delay=args.chunk_delay,
        )
        if not ok and speed != "115200":
            status(f"{speed} transfer failed -> retrying at 115200 baud")
            dev.set_speed("115200", echo=echo)
            speed = "115200"
            ok = dev.download(
                args.addr,
                payload,
                echo=echo,
                chunk_size=args.chunk_size,
                chunk_delay=args.chunk_delay,
            )
        if not ok:
            if 0x80000000 <= args.addr < 0xC0000000:
                print(
                    "\n[loader] note: 0x80000000 is external DDR2. DDR init was "
                    "skipped or failed (--no-ddr-init); remove that flag, run "
                    "'ak3918_uart_loader.py ddrinit', or use --addr 0x48000000 "
                    "for the internal SRAM.",
                    file=sys.stderr,
                )
            return 1
        if speed != "115200":
            dev.set_speed("115200", echo=echo)
        if args.run:
            dev.go(args.addr, echo=echo, run_time=args.run_time)
        return 0
    finally:
        dev.close()


def cmd_read(args):
    echo = None if args.quiet else (lambda data: sys.stdout.buffer.write(data) or sys.stdout.buffer.flush())
    dev = BootROM(
        args.port, args.baudrate, args.password.encode(), char_delay=args.char_delay
    )
    try:
        if args.unlock:
            dev.unlock(timeout=args.unlock_timeout, echo=echo)
        if args.ddr_init:
            run_ddr_init(dev, echo, args)
        speed = choose_speed(args.speed, args.length)
        if speed != "115200":
            status(f"Read is {args.length} bytes -> using {speed} baud transfer")
            dev.set_speed(speed, echo=echo)
        data = dev.upload(
            args.addr,
            args.length,
            echo=echo,
            timeout=args.timeout,
        )
        if speed != "115200":
            dev.set_speed("115200", echo=echo)
        if args.output:
            with open(args.output, "wb") as f:
                f.write(data)
            status(f"Wrote {len(data)} bytes to {args.output}")
        else:
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        return 0
    finally:
        dev.close()


def cmd_ddrinit(args):
    echo = None if args.quiet else (lambda data: sys.stdout.buffer.write(data) or sys.stdout.buffer.flush())
    dev = BootROM(
        args.port, args.baudrate, args.password.encode(), char_delay=args.char_delay
    )
    try:
        if args.unlock:
            dev.unlock(timeout=args.unlock_timeout, echo=echo)
        run_ddr_init(dev, echo, args)
        return 0
    finally:
        dev.close()


def cmd_spidump(args):
    payload_path = args.payload or os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "prebuilt",
        "ak3918ev330",
        "spi_dump.bin",
    )
    if not os.path.exists(payload_path):
        raise BootROMError(f"SPI dump payload not found: {payload_path}")
    with open(payload_path, "rb") as f:
        payload = f.read()
    if args.size <= 0:
        raise BootROMError("dump size must be positive")

    echo = None if args.quiet else (lambda data: sys.stdout.buffer.write(data) or sys.stdout.buffer.flush())
    dev = BootROM(
        args.port, args.baudrate, args.password.encode(), char_delay=args.char_delay
    )
    try:
        if args.unlock:
            dev.unlock(timeout=args.unlock_timeout, echo=echo)
        ok = dev.download(
            0x48000000,
            payload,
            echo=echo,
            chunk_size=args.chunk_size,
            chunk_delay=args.chunk_delay,
        )
        if not ok:
            raise BootROMError("SPI dump payload download failed")

        status(f"Using SPI dump payload: {payload_path} ({len(payload)} bytes)")
        status("Starting SPI flash dump over UART")
        status("Remove any SPI flash short now; payload waits 10s before reading")
        dev.send_line("go", echo=echo)
        dev.wait_for([INPUT_ADDR_PROMPT], timeout=2.0, echo=echo)
        dev.send_line("48000000", echo=echo)
        dev.wait_for([b"SPID"], timeout=5.0, echo=echo)
        status("Payload started; waiting for 10s pre-read delay and first flash bytes...")

        wire_time = args.size * 10.0 / max(1, dev.ser.baudrate)
        deadline = time.monotonic() + max(60.0, wire_time * 2.0 + 60.0)
        written = 0
        last_progress = 0.0
        with open(args.output, "wb") as out:
            while written < args.size:
                if not dev.rx:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise BootROMError(
                            f"timeout reading SPI flash; got {written}/{args.size} bytes"
                        )
                    dev._read_available(min(remaining, 0.05))
                    continue
                take = min(len(dev.rx), args.size - written)
                out.write(bytes(dev.rx[:take]))
                out.flush()
                del dev.rx[:take]
                written += take
                now = time.monotonic()
                if written >= args.size or now - last_progress >= 1.0:
                    status(
                        f"Reading SPI flash {written}/{args.size} bytes "
                        f"({written * 100 // args.size}%)"
                    )
                    last_progress = now
        dev.wait_for([SHELL_PROMPT], timeout=10.0, echo=echo)
        status(f"Wrote {written} bytes to {args.output}")
        return 0
    finally:
        dev.close()


def cmd_spiwrite(args):
    payload_path = args.payload or os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "prebuilt",
        "ak3918ev330",
        "spi_write.bin",
    )
    if not os.path.exists(payload_path):
        raise BootROMError(f"SPI write payload not found: {payload_path}")
    with open(payload_path, "rb") as f:
        payload = f.read()
    with open(args.file, "rb") as f:
        image = f.read()
    if not image:
        raise BootROMError("flash image is empty")
    flash_size = 0x800000
    if len(image) > flash_size:
        raise BootROMError(f"flash image too large: {len(image)} > {flash_size}")
    if len(image) < flash_size:
        image += b"\xff" * (flash_size - len(image))

    echo = None if args.quiet else (lambda data: sys.stdout.buffer.write(data) or sys.stdout.buffer.flush())
    dev = BootROM(
        args.port, args.baudrate, args.password.encode(), char_delay=args.char_delay
    )
    try:
        if args.unlock:
            dev.unlock(timeout=args.unlock_timeout, echo=echo)
        ok = dev.download(
            0x48000000,
            payload,
            echo=echo,
            chunk_size=args.chunk_size,
            chunk_delay=args.chunk_delay,
        )
        if not ok:
            raise BootROMError("SPI write payload download failed")

        status(f"Using SPI write payload: {payload_path} ({len(payload)} bytes)")
        status("Remove any SPI flash short now; payload waits 10s then erases flash")
        dev.send_line("go", echo=echo)
        dev.wait_for([INPUT_ADDR_PROMPT], timeout=2.0, echo=echo)
        dev.send_line("48000000", echo=echo)
        dev.wait_for([b"WPSI"], timeout=5.0, echo=echo)
        status("SPI writer started; waiting for chip erase to finish...")
        dev.wait_for([b"WRDY"], timeout=180.0, echo=echo)
        status(f"Sending {len(image)} bytes to flash over UART...")

        total = len(image)
        last_progress = 0.0
        for offset in range(0, total, 256):
            chunk = image[offset : offset + 256]
            dev.ser.write(chunk)
            dev.ser.flush()
            sent = offset + len(chunk)
            now = time.monotonic()
            if sent >= total or now - last_progress >= 1.0:
                status(
                    f"Writing SPI flash {sent}/{total} bytes "
                    f"({sent * 100 // total}%)"
                )
                last_progress = now
        dev.wait_for([b"WDUN"], timeout=60.0, echo=echo)
        dev.wait_for([SHELL_PROMPT], timeout=10.0, echo=echo)
        status(f"Wrote {len(image)} bytes to SPI flash from {args.file}")
        return 0
    finally:
        dev.close()


def main():
    parser = argparse.ArgumentParser(
        description="Send/read payloads via AK3918AV130 BootROM UART shell"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_send = sub.add_parser("send", help="download a binary file to RAM")
    common_args(p_send)
    p_send.add_argument("file", help="raw binary payload to load")
    p_send.add_argument(
        "--addr", type=parse_int, default=0x80000000, help="load address"
    )
    p_send.add_argument(
        "--run", action="store_true", help="issue 'go' at the load address"
    )
    p_send.add_argument(
        "--run-time",
        type=float,
        default=2.0,
        help="seconds to stream payload output after go",
    )
    p_send.set_defaults(func=cmd_send)

    p_read = sub.add_parser("read", help="read memory via the upload command")
    common_args(p_read)
    p_read.add_argument("addr", type=parse_int)
    p_read.add_argument("length", type=parse_int)
    p_read.add_argument("output", nargs="?", help="output file (default stdout)")
    p_read.add_argument("--timeout", type=float, default=None)
    p_read.set_defaults(func=cmd_read)

    p_ddr = sub.add_parser(
        "ddrinit", help="initialize DDR2 using the flash-header register script"
    )
    common_args(p_ddr)
    p_ddr.set_defaults(func=cmd_ddrinit)

    p_spi = sub.add_parser(
        "spidump", help="dump SPI NOR flash using the EV330 UART flash-reader payload"
    )
    common_args(p_spi)
    p_spi.add_argument("output", help="output raw flash file")
    p_spi.add_argument(
        "--size",
        type=parse_int,
        default=0x800000,
        help="bytes to dump from flash offset 0 (default: 0x800000)",
    )
    p_spi.add_argument(
        "--payload",
        default=None,
        help="override the SPI dump payload binary",
    )
    p_spi.set_defaults(func=cmd_spidump)

    p_spiw = sub.add_parser(
        "spiwrite", help="erase and write SPI NOR flash using the EV330 writer payload"
    )
    common_args(p_spiw)
    p_spiw.add_argument("file", help="raw 8 MiB flash image to write")
    p_spiw.add_argument(
        "--payload",
        default=None,
        help="override the SPI write payload binary",
    )
    p_spiw.set_defaults(func=cmd_spiwrite)

    args = parser.parse_args()
    try:
        return args.func(args)
    except BootROMError as exc:
        print(f"\n[loader] error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n[loader] interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
