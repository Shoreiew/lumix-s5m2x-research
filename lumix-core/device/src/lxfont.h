#ifndef LXFONT_H
#define LXFONT_H
#include "lx.h"

enum { LX_FACE_R13, LX_FACE_R17, LX_FACE_B17, LX_FACE_B22, LX_FACES };

typedef struct {
    const uint8_t *records; /* 13 bytes each, sorted by code point */
    const uint8_t *bits;    /* 4 bits per pixel, high nibble first */
    uint32_t count;
    int ascent, descent;
} LxFace;

bool lx_font_init(void);
const LxFace *lx_face(int face);
int lx_face_line(int face); /* ascent + descent */
/* Returns the 13-byte record for a code point, or the '?' record when it is missing. */
const uint8_t *lx_glyph(const LxFace *face, uint32_t cp);
#endif
