#include "lxfont.h"

static LxFace faces[LX_FACES];

static uint32_t rd32(const uint8_t *p) { return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24); }

bool lx_font_init(void)
{
    const uint8_t *p = lx_font_blob();
    if (!p || p[0] != 'L' || p[1] != 'X' || p[2] != 'F' || p[3] != 'N') return false;
    uint32_t n = rd32(p + 4);
    if (n != LX_FACES) return false;
    p += 8;
    for (uint32_t i = 0; i < n; i++) {
        faces[i].count = rd32(p + 4);
        faces[i].ascent = (int)rd32(p + 8);
        faces[i].descent = (int)rd32(p + 12);
        faces[i].records = p + 16;
        p += 16 + faces[i].count * 13;
    }
    for (uint32_t i = 0; i < n; i++) faces[i].bits = p;
    return true;
}

const LxFace *lx_face(int face) { return &faces[face]; }
int lx_face_line(int face) { return faces[face].ascent + faces[face].descent; }

const uint8_t *lx_glyph(const LxFace *face, uint32_t cp)
{
    uint32_t lo = 0, hi = face->count;
    while (lo < hi) {
        uint32_t mid = (lo + hi) / 2;
        uint32_t v = rd32(face->records + mid * 13);
        if (v == cp) return face->records + mid * 13;
        if (v < cp) lo = mid + 1; else hi = mid;
    }
    return face->records + (0x3F - 0x20) * 13; /* '?' : the table starts at U+0020 */
}
