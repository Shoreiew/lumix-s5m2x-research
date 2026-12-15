#include "lxgfx.h"
#include "lxfont.h"

uint8_t lx_fb[LX_W * LX_H * 3];

static bool clip_on;
static int clip_x0, clip_y0, clip_x1, clip_y1;

void lx_clip_set(int x, int y, int w, int h)
{
    clip_on = true;
    clip_x0 = x < 0 ? 0 : x;
    clip_y0 = y < 0 ? 0 : y;
    clip_x1 = x + w > LX_W ? LX_W : x + w;
    clip_y1 = y + h > LX_H ? LX_H : y + h;
}

void lx_clip_reset(void) { clip_on = false; }

static inline bool hidden(int x, int y)
{
    return clip_on && (x < clip_x0 || y < clip_y0 || x >= clip_x1 || y >= clip_y1);
}

static inline void put(int x, int y, LxColor c)
{
    if (x < 0 || y < 0 || x >= LX_W || y >= LX_H || hidden(x, y)) return;
    uint8_t *p = lx_fb + ((size_t)y * LX_W + x) * 3;
    p[0] = c.r; p[1] = c.g; p[2] = c.b;
}

void lx_clear(LxColor c) { lx_rect(0, 0, LX_W, LX_H, c); }

void lx_rect(int x, int y, int w, int h, LxColor c)
{
    int x1 = x + w, y1 = y + h;
    if (x < 0) x = 0;
    if (y < 0) y = 0;
    if (x1 > LX_W) x1 = LX_W;
    if (y1 > LX_H) y1 = LX_H;
    for (int j = y; j < y1; j++)
        for (int i = x; i < x1; i++) put(i, j, c);
}

void lx_blend(int x, int y, int w, int h, LxColor c, uint8_t alpha)
{
    int x1 = x + w, y1 = y + h;
    if (x < 0) x = 0;
    if (y < 0) y = 0;
    if (x1 > LX_W) x1 = LX_W;
    if (y1 > LX_H) y1 = LX_H;
    if (clip_on) {
        if (x < clip_x0) x = clip_x0;
        if (y < clip_y0) y = clip_y0;
        if (x1 > clip_x1) x1 = clip_x1;
        if (y1 > clip_y1) y1 = clip_y1;
    }
    for (int j = y; j < y1; j++) {
        for (int i = x; i < x1; i++) {
            uint8_t *p = lx_fb + ((size_t)j * LX_W + i) * 3;
            p[0] = (uint8_t)(p[0] + ((int)c.r - p[0]) * alpha / 255);
            p[1] = (uint8_t)(p[1] + ((int)c.g - p[1]) * alpha / 255);
            p[2] = (uint8_t)(p[2] + ((int)c.b - p[2]) * alpha / 255);
        }
    }
}

void lx_rgba(const uint8_t *src, int w, int h, int x, int y)
{
    for (int j = 0; j < h; j++) {
        int py = y + j;
        if (py < 0 || py >= LX_H) continue;
        for (int i = 0; i < w; i++) {
            int px = x + i;
            if (px < 0 || px >= LX_W || hidden(px, py)) continue;
            const uint8_t *s = src + ((size_t)j * w + i) * 4;
            uint8_t a = s[3];
            if (!a) continue;
            uint8_t *d = lx_fb + ((size_t)py * LX_W + px) * 3;
            d[0] = (uint8_t)(d[0] + ((int)s[0] - d[0]) * a / 255);
            d[1] = (uint8_t)(d[1] + ((int)s[1] - d[1]) * a / 255);
            d[2] = (uint8_t)(d[2] + ((int)s[2] - d[2]) * a / 255);
        }
    }
}

/* True when (i, j) lies inside a rounded rectangle. */
static bool inside(int i, int j, int x, int y, int w, int h, int r)
{
    if (i < x || j < y || i >= x + w || j >= y + h) return false;
    if (r <= 0) return true;
    int cx = i < x + r ? x + r : (i >= x + w - r ? x + w - r - 1 : i);
    int cy = j < y + r ? y + r : (j >= y + h - r ? y + h - r - 1 : j);
    int dx = i - cx, dy = j - cy;
    return dx * dx + dy * dy <= r * r;
}

void lx_round(int x, int y, int w, int h, int radius, LxColor c)
{
    if (w <= 0 || h <= 0) return;
    if (radius * 2 > w) radius = w / 2;
    if (radius * 2 > h) radius = h / 2;
    for (int j = y; j < y + h; j++)
        for (int i = x; i < x + w; i++)
            if (inside(i, j, x, y, w, h, radius)) put(i, j, c);
}

void lx_round_border(int x, int y, int w, int h, int radius, int edge, LxColor fill, LxColor border)
{
    lx_round(x, y, w, h, radius, border);
    if (edge > 0 && w > 2 * edge && h > 2 * edge)
        lx_round(x + edge, y + edge, w - 2 * edge, h - 2 * edge, radius > edge ? radius - edge : 0, fill);
}

void lx_circle(int cx, int cy, int radius, LxColor c)
{
    for (int j = cy - radius; j <= cy + radius; j++)
        for (int i = cx - radius; i <= cx + radius; i++) {
            int dx = i - cx, dy = j - cy;
            if (dx * dx + dy * dy <= radius * radius) put(i, j, c);
        }
}

void lx_ring(int cx, int cy, int radius, int thickness, LxColor c)
{
    int inner = radius - thickness, r2 = radius * radius, in2 = inner > 0 ? inner * inner : 0;
    for (int j = cy - radius; j <= cy + radius; j++)
        for (int i = cx - radius; i <= cx + radius; i++) {
            int dx = i - cx, dy = j - cy, d = dx * dx + dy * dy;
            if (d <= r2 && d >= in2) put(i, j, c);
        }
}

static void glyph(const LxFace *face, const uint8_t *rec, int x, int y, LxColor c)
{
    int w = rec[5], h = rec[6], gx = x + (int8_t)rec[7], gy = y + face->ascent + (int8_t)rec[8];
    const uint8_t *bits = face->bits + ((uint32_t)rec[9] | ((uint32_t)rec[10] << 8) | ((uint32_t)rec[11] << 16) | ((uint32_t)rec[12] << 24));
    for (int j = 0; j < h; j++) {
        int py = gy + j;
        if (py < 0 || py >= LX_H) continue;
        for (int i = 0; i < w; i++) {
            int px = gx + i;
            if (px < 0 || px >= LX_W || hidden(px, py)) continue;
            uint8_t byte = bits[(j * w + i) / 2];
            int a = (i + j * w) % 2 == 0 ? byte >> 4 : byte & 15;
            if (!a) continue;
            uint8_t *p = lx_fb + ((size_t)py * LX_W + px) * 3;
            p[0] = (uint8_t)(p[0] + ((int)c.r - p[0]) * a / 15);
            p[1] = (uint8_t)(p[1] + ((int)c.g - p[1]) * a / 15);
            p[2] = (uint8_t)(p[2] + ((int)c.b - p[2]) * a / 15);
        }
    }
}

int lx_text(int face, int x, int y, const char *s, LxColor c)
{
    const LxFace *f = lx_face(face);
    const char *p = s;
    for (uint32_t cp; (cp = lx_utf8(&p));) {
        const uint8_t *rec = lx_glyph(f, cp);
        glyph(f, rec, x, y, c);
        x += rec[4];
    }
    return x;
}

int lx_text_w(int face, const char *s)
{
    const LxFace *f = lx_face(face);
    const char *p = s;
    int w = 0;
    for (uint32_t cp; (cp = lx_utf8(&p));) w += lx_glyph(f, cp)[4];
    return w;
}

int lx_text_fit(int face, int x, int y, int max_w, const char *s, LxColor c)
{
    const LxFace *f = lx_face(face);
    if (lx_text_w(face, s) <= max_w) return lx_text(face, x, y, s, c);
    int dots = lx_glyph(f, 0x2026)[4], used = 0;
    const char *p = s;
    for (uint32_t cp; (cp = lx_utf8(&p));) {
        const uint8_t *rec = lx_glyph(f, cp);
        if (used + rec[4] + dots > max_w) break;
        glyph(f, rec, x + used, y, c);
        used += rec[4];
    }
    return lx_text(face, x + used, y, "\xe2\x80\xa6", c);
}
