CC ?= clang
ZIG_PY ?= python3 -m ziglang cc
CFLAGS = -O3 -Wall -Wextra -std=c99 -ffast-math -pthread
LDFLAGS = -lm -pthread
SRCS = main.c align.c merge.c finish.c io_dng_lut.c livecomp_hook.c superres.c

all: hdrplus_full aarch64

hdrplus_full: $(SRCS) hdrplus.h
	$(CC) $(CFLAGS) -o $@ $(SRCS) $(LDFLAGS)

aarch64: $(SRCS) hdrplus.h
	$(ZIG_PY) -target aarch64-linux-musl -O3 -std=c99 -ffast-math -pthread -static -s -o hdrplus_full_a64 $(SRCS) $(LDFLAGS)

clean:
	rm -f hdrplus_full hdrplus_full_a64
