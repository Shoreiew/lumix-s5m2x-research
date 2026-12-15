#ifndef LXMENU_H
#define LXMENU_H
#include "lx.h"
#include "lumix.h"

enum { LX_ROW_EXT, LX_ROW_NODE, LX_ROW_BACK, LX_ROW_THEME };
typedef struct { uint8_t kind; uint16_t ref; } LxRow;

typedef struct {
    LxRow rows[192];
    uint16_t n, focus;
    uint8_t tab;
    bool has_parent;
    LxRow parent;
    const char *title;
} LxPage;

enum { LX_THEMES = 8, LX_EXT_ROWS = 9 };

typedef struct {
    LxCore core;
    uint8_t values[LX_EXT_ROWS]; /* toggle: 0/1, choice: option index */
    uint8_t theme, accent;       /* accent: 0 theme colour, 1 orange, 2 blue, 3 green */
    bool fullscreen;
    bool safe; /* OSD-safe layout: hide our header/footer, keep the panels clear of camera OSD bands */
    LxPage page;
    LxPage stack[4];
    uint8_t depth;
    int scroll;
    const char *note;
    uint32_t note_until, ticks;
} LxMenu;

bool lx_menu_init(LxMenu *m);
/* Keys: u d l r (arrows), e (SET), b (MENU), t (next category), f (fullscreen), q (quit). */
bool lx_menu_key(LxMenu *m, char key);
void lx_menu_set_safe(LxMenu *m, bool safe);
void lx_menu_render(LxMenu *m);
void lx_menu_state(const LxMenu *m, char *buf, size_t cap);
const char *lx_menu_theme_name(uint8_t theme);
#endif
