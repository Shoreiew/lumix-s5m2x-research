/* Asset blobs linked into the device binary. Built from build/font.bin and build/native.bin. */
#include <stdint.h>

__asm__(".section .rodata\n"
        ".balign 16\n"
        ".global lx_font_data\n"
        "lx_font_data:\n"
        ".incbin \"build/font.bin/"\n"
        ".balign 16\n"
        ".global lx_native_data\n"
        "lx_native_data:\n"
        ".incbin \"build/native.bin/"\n"
        ".balign 16\n"
        ".global lx_cast_data\n"
        "lx_cast_data:\n"
        ".incbin \"build/cast.bin/"\n");

extern const uint8_t lx_font_data[], lx_native_data[], lx_cast_data[];
const uint8_t *lx_font_blob(void) { return lx_font_data; }
const uint8_t *lx_native_blob(void) { return lx_native_data; }
const uint8_t *lx_cast_blob(void) { return lx_cast_data; }
