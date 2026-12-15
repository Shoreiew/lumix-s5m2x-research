# On-device menu: host test build and aarch64 freestanding build.
#   make            build/lxhost            (runs on this machine, writes PPM frames)
#   make dev        build/lumix-core.elf    (static aarch64, no libc, runs on the camera's Linux)
#   make assets     regenerate build/font.bin, build/native.bin and build/cast.bin
CC ?= clang
PY ?= python3
CFLAGS = -std=c11 -Wall -Wextra -Werror -O2 -Isrc -I..
COMMON = src/lxbase.c src/lxfont.c src/lxgfx.c src/lxnative.c src/lxmenu.c ../core.c ../plugins/thirds.c ../plugins/rec_border.c
DEVFLAGS = --target=aarch64-linux-gnu -ffreestanding -nostdlib -fno-builtin -fno-stack-protector -fno-pie -static \
           -fuse-ld=lld -Wl,-e,_start
ASSETS = build/font.bin build/native.bin build/cast.bin

.PHONY: all dev emu assets check clean
all: build/lxhost
dev: build/lumix-core.elf
emu: build/lumix-core-emu.elf

build/lxhost: $(COMMON) src/host_main.c $(ASSETS)
	$(CC) $(CFLAGS) $(COMMON) src/host_main.c -o $@

DEV_SRC = $(COMMON) src/dev_main.c src/dev_crt.c src/blobs_dev.c
build/lumix-core.elf: $(DEV_SRC) $(ASSETS)
	$(CC) $(CFLAGS) $(DEVFLAGS) $(DEV_SRC) -o $@

# Emulator direct-boot build: adds the transparent-OSD bootstrap (see dev_main.c).
build/lumix-core-emu.elf: $(DEV_SRC) $(ASSETS)
	$(CC) $(CFLAGS) $(DEVFLAGS) -DLX_EMU_OSD $(DEV_SRC) -o $@

$(ASSETS): tools/gen_assets.py ../menu/native.json $(wildcard src/*.[ch]) assets/NotoSansSC_400Regular.ttf assets/NotoSansSC_700Bold.ttf $(wildcard assets/cast/*.png)
	$(PY) tools/gen_assets.py

assets:
	$(PY) tools/gen_assets.py

check: build/lxhost
	python3 tools/check_host.py

clean:
	rm -f build/lxhost build/lumix-core.elf build/lumix-core-emu.elf
