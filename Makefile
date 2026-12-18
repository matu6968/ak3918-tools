PYTHON  ?= python3
AS      = arm-none-eabi-as
OBJCOPY = arm-none-eabi-objcopy
ASFLAGS ?= -mcpu=arm926ej-s

# No SPI dump is provided here, you will need to dump from your own camera.
FLASH   ?= ak3918_spi_8mb.bin

.PHONY: all clean regen-ddr

all: hello.bin ddr_init.bin

%.o: %.S
	$(AS) $(ASFLAGS) -o $@ $<

%.bin: %.o
	$(OBJCOPY) -O binary $< $@

# Re-extract ddr_init.S / ddr_init_regs.txt / ddr_init.bin from the flash header
# and rebuild it as a loadable SRAM helper.
regen-ddr: $(FLASH) extract_ddr_init.py
	$(PYTHON) extract_ddr_init.py $(FLASH) --out ddr_init

clean:
	rm -f hello.o hello.bin ddr_init.o ddr_init.bin
