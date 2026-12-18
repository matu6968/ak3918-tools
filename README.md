# ak3918-tools

Tools for unbricking and accessing the UART BootROM within Anyka AK3918 SoC's such as for the Anyka AK3918AV130.

By default you can only download images over USB if the SPI flash gets corrupted, but the BootROM has a hidden undocumented UART
mode where after entering a password, you can upload whatever code you want over UART (including to DDR after initialising it.)

## How is this possible?

This was done by dumping the ~32 KB BootROM over the stock vendor U-Boot using `md.b 0x0 0x8000`, then using
[uboot-mdb-dump](https://github.com/gmbnomis/uboot-mdb-dump) to turn the dump into a binary and then analysing the binary in Ghidra. 

Later it turned out the password was just `kkk` and you got in, i am unsure if it does apply it other AK3918 SoC's but if it does then
it's a universal UART entrypoint for Anyka SoC's to recover them over UART.

## Usage

A full one will be written later, so take [USAGE.md](USAGE.md) for reference.

Before running any commands, you will need to put your device into BootROM mode (for example by shorting pins 2 and 3 of SPI or having a corrupted SPI image beforehand)
and plug in the UART pins from your UART adapter to your device.

Then for any commands below, run them before powering on your device while entering BootROM mode. 

> [!NOTE]
> Take your time to enter BootROM mode, you will know you entered it correctly upon seeing `BootROM password prompt detected`.
>
> If you need more time to enter BootROM mode (by default it's 60 seconds), specify your desired `--unlock-timeout` in seconds or use `--unlock-timeout 0`
> to wait indefinitely.

To load a binary into RAM and execute it, use this command:

```bash
# SRAM only (limited to 8 KiB)
python3 '/zram/infinity6-re/ak3918_uart_loader.py'  send <path-to-binary>  --addr 0x49000000 --run
# DDR (requires DDR init image to be loaded first)
python3 '/zram/infinity6-re/ak3918_uart_loader.py'  send <path-to-binary>  --addr 0x80000000 --run
```

> [!WARNING]
> To use DDR (addresses `0x80000000` or higher), you will need to initialize the DDR first by dumping the DDR init pattern off your camera image, otherwaise
> you are limited to a 8 KiB image loaded to SRAM at address `0x49000000`.
>
> Currently a prebuilt one exists for the AK3918AV130, adding patterns for other SoCs will be welcome within a PR.

## License

MIT, except for the BootROM dump in prebuilt/ak3918av130/ak3918av130-bootrom.bin which is (c) Anyka Microelectronic Ltd.


