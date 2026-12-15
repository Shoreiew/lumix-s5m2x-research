#ifndef LX_BASE_H
#define LX_BASE_H
/* Shared helpers for the on-device menu. No libc is required on the device build. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define LX_W 960
#define LX_H 640

typedef struct { uint8_t r, g, b; } LxColor;
static inline LxColor lx_rgb(uint32_t v) { return (LxColor){(uint8_t)(v >> 16), (uint8_t)(v >> 8), (uint8_t)v}; }

void *lx_memset(void *d, int c, size_t n);
void *lx_memcpy(void *d, const void *s, size_t n);
size_t lx_strlen(const char *s);
bool lx_streq(const char *a, const char *b);
uint32_t lx_utf8(const char **s); /* decodes one code point and advances; 0 at the end */

/* Tiny text builder for logs and state lines. */
typedef struct { char *buf; size_t cap, len; } LxText;
void lx_text_init(LxText *t, char *buf, size_t cap);
void lx_text_str(LxText *t, const char *s);
void lx_text_u32(LxText *t, uint32_t v);

/* Asset blobs: files on the host build, .incbin data on the device build. */
const uint8_t *lx_font_blob(void);
const uint8_t *lx_native_blob(void);
const uint8_t *lx_cast_blob(void);
#endif
