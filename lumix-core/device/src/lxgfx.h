#ifndef LXGFX_H
#define LXGFX_H
#include "lx.h"

extern uint8_t lx_fb[LX_W * LX_H * 3];

void lx_clear(LxColor c);
/* Drawing is limited to this rectangle until lx_clip_reset(). */
void lx_clip_set(int x, int y, int w, int h);
void lx_clip_reset(void);
void lx_rect(int x, int y, int w, int h, LxColor c);
void lx_blend(int x, int y, int w, int h, LxColor c, uint8_t alpha);
void lx_rgba(const uint8_t *src, int w, int h, int x, int y);
void lx_round(int x, int y, int w, int h, int radius, LxColor c);
void lx_round_border(int x, int y, int w, int h, int radius, int edge, LxColor fill, LxColor border);
void lx_circle(int cx, int cy, int radius, LxColor c);
void lx_ring(int cx, int cy, int radius, int thickness, LxColor c);
int lx_text(int face, int x, int y, const char *s, LxColor c);                  /* returns the advance */
int lx_text_w(int face, const char *s);
int lx_text_fit(int face, int x, int y, int max_w, const char *s, LxColor c);    /* adds an ellipsis when too wide */
#endif
