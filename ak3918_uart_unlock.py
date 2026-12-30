#!/usr/bin/env python3
"""
Auto-unlock monitor for the Anyka AK3918AV130 BootROM UART boot mode.

BootROM password gate (FUN_00003aac):
  - prints "Wait input passw...:"
  - reads 3 characters, echoing each one
  - compares them against the low bytes of three words at 0x4ef0
    (0x6b, 0x6b, 0x6b) => password "kkk"
  - on success: prints "-> -> ->\n" and enters "H322LS_UART_BOOT>#"
  - on failure: prints "wrong\n" or "Timout.\n"

This script watches the serial port, answers the password prompt
automatically, and (by default) hands the console over to your terminal once
"H322LS_UART_BOOT>#" appears.

Start it before resetting/power-cycling the camera, because the BootROM only
prints the password prompt once at boot.
"""

import argparse
import errno
import os
import select
import sys
import time

try:
    import serial
except ImportError:
    sys.exit("pyserial is required: python3 -m pip install pyserial")

DEFAULT_PORT = "/dev/ttyACM0"
DEFAULT_BAUD = 115200
DEFAULT_PASSWORD = b"kkk"

PROMPT = b"Wait input passw"
# Different AK3918 BootROM variants use different prefixes but all end in
# UART_BOOT># (H322LS, SunH3B, SUNDANCEH3B, ...).
SHELL_PROMPT = b"UART_BOOT>#"
MASSBOOT_PROMPT = b"Massboot>#"

SUCCESS = b"-> -> ->"
FAIL_WRONG = b"wrong"
FAIL_TIMEOUT = b"Timout"
PASSWORD_CHAR_DELAY = 0.01


def write_all(stream, data: bytes) -> None:
    stream.write(data)
    stream.flush()


def write_slow(stream, data: bytes) -> None:
    # Some BootROM variants drop bytes sent in a single UART FIFO batch, so
    # feed the password one character at a time like a human typing it.
    for byte in data:
        stream.write(bytes([byte]))
        stream.flush()
        time.sleep(PASSWORD_CHAR_DELAY)


def run(args: argparse.Namespace) -> int:
    ser = serial.Serial(
        args.port,
        args.baud,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=0,
        write_timeout=2,
    )
    ser.reset_input_buffer()

    password = args.password.encode()
    if not password:
        sys.exit("password must not be empty")

    state = "waiting_for_prompt"
    buf = bytearray()

    stdin_fd = sys.stdin.fileno()
    interactive = args.shell and sys.stdin.isatty()

    old_term = None
    if interactive:
        import termios
        import tty

        old_term = termios.tcgetattr(stdin_fd)
        tty.setraw(stdin_fd)

    try:
        while True:
            rlist = [ser.fileno()]
            if args.shell:
                rlist.append(stdin_fd)
            readable, _, _ = select.select(rlist, [], [], 0.05)

            if ser.fileno() in readable:
                try:
                    data = os.read(ser.fileno(), 4096)
                except BlockingIOError:
                    data = b""
                except OSError as exc:
                    if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                        data = b""
                    else:
                        raise
                if data:
                    if state != "unlocked":
                        if args.quiet:
                            pass
                        else:
                            write_all(sys.stdout.buffer, data)
                    elif not interactive:
                        write_all(sys.stdout.buffer, data)

                    if state == "waiting_for_prompt":
                        buf.extend(data)
                        if MASSBOOT_PROMPT in buf and PROMPT not in buf:
                            print(
                                "[unlock] failed: device is already at the massboot "
                                "shell (password gate timed out; reset the camera)",
                                file=sys.stderr,
                            )
                            if not args.retry:
                                return 1
                            buf.clear()
                        elif PROMPT in buf:
                            buf.clear()
                            write_slow(ser, password)
                            print(
                                f"\n[unlock] password prompt detected -> sent {password!r}",
                                file=sys.stderr,
                            )
                            state = "waiting_for_result"
                            buf.extend(data[data.find(PROMPT) + len(PROMPT):])
                            # Re-check result in case success bytes followed immediately.
                            if SUCCESS in buf or SHELL_PROMPT in buf:
                                state = "unlocked"
                                print("[unlock] success, shell ready", file=sys.stderr)
                                if not args.shell:
                                    return 0
                                buf.clear()
                        if len(buf) > 8192:
                            del buf[:-1024]

                    elif state == "waiting_for_result":
                        buf.extend(data)
                        if SUCCESS in buf or SHELL_PROMPT in buf:
                            state = "unlocked"
                            buf.clear()
                            print("[unlock] success, shell ready", file=sys.stderr)
                            if args.shell:
                                write_all(
                                    sys.stderr.buffer,
                                    b"\r\n[attached to UART boot shell; Ctrl-] to exit]\r\n",
                                )
                            else:
                                return 0
                        elif (
                            FAIL_WRONG in buf
                            or FAIL_TIMEOUT in buf
                            or MASSBOOT_PROMPT in buf
                        ):
                            reason = (
                                "wrong password"
                                if FAIL_WRONG in buf
                                else "timed out before password"
                            )
                            print(f"[unlock] failed: {reason}", file=sys.stderr)
                            if not args.retry:
                                return 1
                            state = "waiting_for_prompt"
                            buf.clear()
                        elif len(buf) > 8192:
                            del buf[:-1024]

                    elif state == "unlocked":
                        if not interactive and args.shell:
                            write_all(sys.stdout.buffer, data)
                        elif interactive:
                            write_all(sys.stdout.buffer, data)

            if state == "unlocked" and args.shell and stdin_fd in readable:
                user = os.read(stdin_fd, 1024)
                if not user:
                    break
                # Ctrl-] exits the monitor.
                if b"\x1d" in user:
                    before = user.split(b"\x1d", 1)[0]
                    if before:
                        ser.write(before)
                    break
                ser.write(user)
                ser.flush()

    except KeyboardInterrupt:
        pass
    finally:
        if interactive and old_term is not None:
            import termios

            termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_term)
        ser.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Detect AK3918 BootROM UART password prompt and unlock it."
    )
    parser.add_argument(
        "-p", "--port", default=DEFAULT_PORT, help=f"serial port (default: {DEFAULT_PORT})"
    )
    parser.add_argument(
        "-b", "--baud", type=int, default=DEFAULT_BAUD, help="baud rate (default: 115200)"
    )
    parser.add_argument(
        "--password",
        default=DEFAULT_PASSWORD.decode(),
        help="BootROM password (default: kkk)",
    )
    parser.add_argument(
        "--no-shell",
        dest="shell",
        action="store_false",
        help="exit as soon as the boot shell prompt is reached",
    )
    parser.add_argument(
        "--no-retry",
        dest="retry",
        action="store_false",
        help="stop if the BootROM reports wrong password/timeout",
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true", help="suppress BootROM output until unlocked"
    )
    args = parser.parse_args()

    if not os.path.exists(args.port):
        sys.exit(f"serial port not found: {args.port}")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
