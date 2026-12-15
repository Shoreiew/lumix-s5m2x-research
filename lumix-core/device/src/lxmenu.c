#include "lxmenu.h"
#include "lxfont.h"
#include "lxgfx.h"
#include "lxnative.h"

extern const LxPlugin thirds, rec_border;

/* ---------------------------------------------------------------- themes */

typedef struct {
    const char *id, *name;
    uint32_t bg, panel, panel2, line, text, muted, faint, accent, ink, focus, sw_off, bar;
    uint8_t focus_a, radius, row_radius, edge, shadow, layout;
    bool solid_focus, sel_fill, outline, cast;
} LxTheme;

/* Layout ids: 0 rail|list|preview, 1 rail|preview|list, 2 preview|list|rail, 3 list|preview|rail */
static const LxTheme themes[LX_THEMES] = {
    {.id="dark", .name="深色", .bg=0x101113, .panel=0x1b1d20, .panel2=0x26292e, .line=0x2f3339, .text=0xeceef1, .muted=0xa2a8b0, .faint=0x6c727b,
     .accent=0xf08a24, .ink=0x1b1205, .focus=0xf08a24, .sw_off=0x3b4047, .bar=0xf08a24, .focus_a=76, .radius=12, .row_radius=8, .edge=1, .shadow=0, .layout=0},
    {.id="light", .name="浅色", .bg=0xe7e9ed, .panel=0xffffff, .panel2=0xf0f1f4, .line=0xd5d9df, .text=0x1a1c20, .muted=0x59606a, .faint=0x8b919a,
     .accent=0xf08a24, .ink=0x1b1205, .focus=0xf08a24, .sw_off=0xc3c8cf, .bar=0xf08a24, .focus_a=76, .radius=12, .row_radius=8, .edge=1, .shadow=0, .layout=0},
    {.id="cartoon", .name="卡通", .bg=0xfff1b8, .panel=0xffffff, .panel2=0xffe66d, .line=0x2b2d42, .text=0x2b2d42, .muted=0x55597a, .faint=0x7a7e9c,
     .accent=0xff5d8f, .ink=0x2b2d42, .focus=0xffd0de, .sw_off=0xc9cbe0, .bar=0xff5d8f, .focus_a=255, .radius=18, .row_radius=14, .edge=3, .shadow=4, .layout=1,
     .solid_focus=true, .sel_fill=true, .outline=true},
    {.id="spongebob", .name="海绵宝宝", .bg=0xbde8f5, .panel=0xfffdf0, .panel2=0xffe986, .line=0x2a5c80, .text=0x172a3a, .muted=0x44586c, .faint=0x65788c,
     .accent=0xffd23f, .ink=0x2a1c00, .focus=0xffe471, .sw_off=0xc9d8e3, .bar=0xe63946, .focus_a=255, .radius=16, .row_radius=12, .edge=2, .shadow=3, .layout=3,
     .outline=true, .cast=true},
    {.id="film", .name="胶片", .bg=0x17130f, .panel=0x211b16, .panel2=0x2b241d, .line=0x3a3027, .text=0xf0e6d2, .muted=0xb8a98f, .faint=0x857661,
     .accent=0xe2a04a, .ink=0x1c1408, .focus=0xe2a04a, .sw_off=0x4a3f33, .bar=0xe2a04a, .focus_a=76, .radius=12, .row_radius=8, .edge=1, .shadow=0, .layout=2},
    {.id="neon", .name="霓虹", .bg=0x070b14, .panel=0x0d1424, .panel2=0x131c31, .line=0x1f2c4a, .text=0xe6f1ff, .muted=0x8fa3c7, .faint=0x5b6d92,
     .accent=0x00e5ff, .ink=0x031018, .focus=0x00e5ff, .sw_off=0x24324f, .bar=0x00e5ff, .focus_a=71, .radius=12, .row_radius=8, .edge=1, .shadow=0, .layout=0},
    {.id="mint", .name="薄荷", .bg=0xeef7f1, .panel=0xffffff, .panel2=0xe2f1e8, .line=0xc9e0d2, .text=0x1c2b23, .muted=0x55705f, .faint=0x7f9a8b,
     .accent=0x0b7a4f, .ink=0xffffff, .focus=0x0b7a4f, .sw_off=0xc5d8cd, .bar=0x0b7a4f, .focus_a=66, .radius=12, .row_radius=8, .edge=1, .shadow=0, .layout=0},
    {.id="mono", .name="极简", .bg=0x000000, .panel=0x0a0a0a, .panel2=0x161616, .line=0x262626, .text=0xffffff, .muted=0xa0a0a0, .faint=0x6a6a6a,
     .accent=0xffffff, .ink=0x000000, .focus=0xffffff, .sw_off=0x3a3a3a, .bar=0xffffff, .focus_a=66, .radius=4, .row_radius=2, .edge=1, .shadow=0, .layout=0},
};

typedef struct { uint32_t accent, ink, focus; uint8_t focus_a; } LxAccent;
static const LxAccent accents[3] = {
    {0xf08a24, 0x1b1205, 0xf08a24, 76}, {0x2f6fe0, 0xffffff, 0x2f6fe0, 82}, {0x1b8255, 0xffffff, 0x1b8255, 82},
};

typedef struct {
    LxColor bg, panel, panel2, line, text, muted, faint, accent, ink, focus, sw_off, bar;
    uint8_t focus_a;
    int radius, row_radius, edge, shadow;
    bool solid_focus, sel_fill, outline;
} LxPal;

static void palette(const LxMenu *m, LxPal *p)
{
    const LxTheme *t = &themes[m->theme];
    *p = (LxPal){lx_rgb(t->bg), lx_rgb(t->panel), lx_rgb(t->panel2), lx_rgb(t->line), lx_rgb(t->text), lx_rgb(t->muted),
                 lx_rgb(t->faint), lx_rgb(t->accent), lx_rgb(t->ink), lx_rgb(t->focus), lx_rgb(t->sw_off), lx_rgb(t->bar),
                 t->focus_a, t->radius, t->row_radius, t->edge, t->shadow, t->solid_focus, t->sel_fill, t->outline};
    if (m->accent) {
        const LxAccent *a = &accents[m->accent - 1];
        p->accent = lx_rgb(a->accent);
        p->ink = lx_rgb(a->ink);
        p->focus = lx_rgb(a->focus);
        p->focus_a = a->focus_a;
        if (t->bar == t->accent) p->bar = lx_rgb(a->accent); /* SpongeBob keeps its red tie bar */
    }
}

/* -------------------------------------------------------------- extension rows */

enum { X_THIRDS, X_BORDER, X_WAVEFORM, X_VECTOR, X_FALSE, X_RECORDING, X_FULLSCREEN, X_THEME, X_ACCENT };
enum { EXT_TOGGLE, EXT_CHOICE, EXT_ACTION, EXT_PLANNED, EXT_MENU };

typedef struct { const char *id, *label, *desc, *src; uint8_t type, noptions; const char *const *options; } LxExt;

static const char *const rec_options[] = {"待机", "录制"};
static const char *const accent_options[] = {"主题色", "橙", "蓝", "绿"};

static const LxExt ext[LX_EXT_ROWS] = {
    {"thirds", "三分构图线", "在取景画面上叠加横竖各两条参考线，辅助构图。", "来源：C 插件 thirds · 设备端运行", EXT_TOGGLE, 0, 0},
    {"rec_border", "录制红框", "相机处于录制状态时，在取景四周显示红框。状态未知时不显示。", "来源：C 插件 rec_border · 设备端运行", EXT_TOGGLE, 0, 0},
    {"waveform", "波形图", "显示亮度波形，辅助判断曝光分布。", "状态：规划中，尚未实现", EXT_PLANNED, 0, 0},
    {"vectorscope", "矢量示波器", "显示色彩分布，辅助判断白平衡与饱和度。", "状态：规划中，尚未实现", EXT_PLANNED, 0, 0},
    {"falsecolor", "假色", "用颜色标出曝光区间。", "状态：规划中，尚未实现", EXT_PLANNED, 0, 0},
    {"recording", "录制状态模拟", "切换宿主提供给插件的录制状态，用来检查录制红框。真实相机上由机身状态给出。", "来源：菜单宿主 · 仅演示用", EXT_CHOICE, 2, rec_options},
    {"fullscreen", "全屏预览", "隐藏菜单，只保留取景画面与叠加层。", "来源：菜单宿主", EXT_ACTION, 0, 0},
    {"theme", "主题", "切换整套菜单外观。每套主题是一组独立定义，可以在 device/src/lxmenu.c 里替换或新增。", "来源：device/src/lxmenu.c", EXT_MENU, 0, 0},
    {"accent", "强调色", "默认使用主题自带的强调色，也可以统一指定为橙、蓝或绿。", "来源：菜单宿主", EXT_CHOICE, 4, accent_options},
};

enum { TABS_NATIVE = 4, TABS_EXT = 3, TABS = TABS_NATIVE + TABS_EXT };
typedef struct { const char *name; uint8_t first, n; } LxTabDef;
static const LxTabDef tab_defs[TABS_EXT] = {
    {"监看辅助", X_THIRDS, 5}, {"取景预览", X_RECORDING, 2}, {"外观", X_THEME, 2},
};

/* ------------------------------------------------------------------ layout */

#define HEAD_H 64
#define FOOT_H 44
#define MAIN_Y (HEAD_H + 14)
#define MAIN_H (LX_H - HEAD_H - FOOT_H - 28)
#define RAIL_X 14
#define RAIL_W 132
#define LIST_X (RAIL_X + RAIL_W + 8)
#define LIST_W 330
#define PV_X (LIST_X + LIST_W + 8)
#define PV_W (LX_W - 14 - PV_X)
#define ROW_H 46
#define TAB_H 58
#define GROUP_HEAD_H 24
#define LIST_HEAD_H 40   /* category strip fixed at the top of the list panel */

/* --------------------------------------------------------------- row helpers */

static LxNode node_of(LxRow row) { LxNode n; lx_native_node(row.ref, &n); return n; }

static const char *row_label(LxRow row)
{
    switch (row.kind) {
    case LX_ROW_EXT: return ext[row.ref].label;
    case LX_ROW_NODE: { LxNode n = node_of(row); return lx_native_str(n.n != LX_NONE ? n.n : n.e); }
    case LX_ROW_THEME: return themes[row.ref].name;
    default: return "返回上一级";
    }
}

static bool row_has_kids(LxRow row)
{
    if (row.kind == LX_ROW_EXT) return ext[row.ref].type == EXT_MENU;
    if (row.kind == LX_ROW_NODE) return node_of(row).nk > 0;
    return false;
}

static bool row_current(const LxMenu *m, LxRow row)
{
    if (row.kind == LX_ROW_THEME) return row.ref == m->theme;
    if (row.kind != LX_ROW_NODE || !m->page.has_parent || m->page.parent.kind != LX_ROW_NODE) return false;
    LxNode n = node_of(row), parent = node_of(m->page.parent);
    return n.ct != LX_NONE && parent.v != LX_NONE && n.cv == parent.v;
}

/* Text of the current value of a row; false when it has none. */
static bool row_value(const LxMenu *m, LxRow row, const char **text)
{
    if (row.kind == LX_ROW_EXT && row.ref == X_THEME) { *text = themes[m->theme].name; return true; }
    if (row.kind != LX_ROW_NODE) return false;
    LxNode n = node_of(row);
    if (n.v == LX_NONE) return false;
    *text = lx_native_str(n.v);
    uint16_t at = n.first;
    for (uint16_t i = 0; i < n.nk; i++) {
        LxNode kid;
        lx_native_node(at, &kid);
        at += kid.size; /* siblings are not contiguous: skip the whole subtree */
        if (kid.ct != LX_NONE && kid.cv == n.v) { *text = lx_native_str(kid.n != LX_NONE ? kid.n : kid.e); break; }
    }
    return true;
}

static const char *tab_name(uint8_t tab)
{
    if (tab >= TABS_NATIVE) return tab_defs[tab - TABS_NATIVE].name;
    LxTab t;
    lx_native_tab(tab, &t);
    return lx_native_str(t.name);
}

/* ------------------------------------------------------------- page handling */

static void fill_page(LxMenu *m, uint8_t tab)
{
    LxPage *p = &m->page;
    p->tab = tab;
    p->has_parent = false;
    p->title = tab_name(tab);
    p->focus = 0;
    p->n = 0;
    if (tab < TABS_NATIVE) {
        LxTab t;
        lx_native_tab(tab, &t);
        uint16_t at = t.first;
        for (uint16_t i = 0; i < t.n; i++) {
            LxNode n;
            lx_native_node(at, &n);
            p->rows[p->n++] = (LxRow){LX_ROW_NODE, at};
            at += n.size;
        }
    } else {
        const LxTabDef *d = &tab_defs[tab - TABS_NATIVE];
        for (uint8_t i = 0; i < d->n; i++) p->rows[p->n++] = (LxRow){LX_ROW_EXT, (uint16_t)(d->first + i)};
    }
}

static void set_tab(LxMenu *m, uint8_t tab)
{
    m->depth = 0;
    m->scroll = 0;
    fill_page(m, tab);
}

static void note(LxMenu *m, const char *text) { m->note = text; m->note_until = m->ticks + 90; }

static void open_sub(LxMenu *m, LxRow row)
{
    if (m->depth >= 4) return;
    m->stack[m->depth++] = m->page;
    LxPage *p = &m->page;
    p->parent = row;
    p->has_parent = true;
    p->title = row_label(row);
    p->n = 0;
    p->rows[p->n++] = (LxRow){LX_ROW_BACK, 0};
    if (row.kind == LX_ROW_EXT) {
        for (uint8_t i = 0; i < LX_THEMES; i++) p->rows[p->n++] = (LxRow){LX_ROW_THEME, i};
    } else {
        LxNode n = node_of(row);
        uint16_t at = n.first;
        for (uint16_t i = 0; i < n.nk; i++) {
            LxNode kid;
            lx_native_node(at, &kid);
            p->rows[p->n++] = (LxRow){LX_ROW_NODE, at};
            at += kid.size;
        }
    }
    p->focus = 1;
    for (uint16_t i = 1; i < p->n; i++)
        if (row_current(m, p->rows[i])) p->focus = i;
    m->scroll = 0;
}

static void go_back(LxMenu *m)
{
    if (!m->depth) { m->page.focus = 0; m->scroll = 0; return; }
    m->page = m->stack[--m->depth];
}

static void move(LxMenu *m, int step)
{
    int n = m->page.n;
    m->page.focus = (uint16_t)((m->page.focus + step + n) % n);
    m->note = 0;
}

static void adjust(LxMenu *m, int dir, bool set)
{
    LxRow row = m->page.rows[m->page.focus];
    if (row.kind == LX_ROW_EXT) {
        const LxExt *e = &ext[row.ref];
        if (e->type == EXT_TOGGLE) m->values[row.ref] = !m->values[row.ref]; /* left, right and SET all flip a switch */
        else if (e->type == EXT_CHOICE) m->values[row.ref] = (uint8_t)((m->values[row.ref] + (dir == 0 ? 1 : dir) + e->noptions) % e->noptions);
        else if (e->type == EXT_ACTION) { m->fullscreen = true; return; }
        else if (e->type == EXT_MENU) { if (set || dir > 0) open_sub(m, row); return; }
        else { note(m, "规划中，尚未实现"); return; }
        if (row.ref == X_ACCENT) m->accent = m->values[X_ACCENT];
        return;
    }
    if (row.kind == LX_ROW_BACK) { if (set || dir != 0) go_back(m); return; }
    if (row.kind == LX_ROW_THEME) { m->theme = (uint8_t)row.ref; return; }
    if (row_has_kids(row)) { if (set || dir > 0) open_sub(m, row); return; }
    note(m, "原厂功能未接入，无法修改");
}

/* ------------------------------------------------------------------- public */

bool lx_menu_init(LxMenu *m)
{
    if (!lx_font_init() || !lx_native_init() || lx_native_tabs() != TABS_NATIVE) return false;
    *m = (LxMenu){0};
    m->core = (LxCore){.capabilities = LX_OVERLAY | LX_REC_STATE};
    if (lx_register(&m->core, &thirds) != LX_OK || lx_register(&m->core, &rec_border) != LX_OK) return false;
    m->values[X_THIRDS] = m->values[X_BORDER] = 1;
    set_tab(m, 0);
    return true;
}

bool lx_menu_key(LxMenu *m, char key)
{
    m->ticks++;
    switch (key) {
    case 'u': move(m, -1); break;
    case 'd': move(m, 1); break;
    case 'l': adjust(m, -1, false); break;
    case 'r': adjust(m, 1, false); break;
    case 'e': adjust(m, 0, true); break;
    case 'b': go_back(m); m->note = 0; break;
    case 't': set_tab(m, (uint8_t)((m->page.tab + 1) % TABS)); m->note = 0; break;
    case 'f': m->fullscreen = !m->fullscreen; break;
    case 'q': return false;
    default: break;
    }
    return true;
}

const char *lx_menu_theme_name(uint8_t theme) { return themes[theme].id; }

void lx_menu_set_safe(LxMenu *m, bool safe) { m->safe = safe; }

void lx_menu_state(const LxMenu *m, char *buf, size_t cap)
{
    LxText t;
    const char *value = "-";
    LxRow row = m->page.rows[m->page.focus];
    lx_text_init(&t, buf, cap);
    lx_text_str(&t, "tab="); lx_text_str(&t, tab_name(m->page.tab));
    lx_text_str(&t, "\tsel="); lx_text_str(&t, row_label(row));
    lx_text_str(&t, "\trows="); lx_text_u32(&t, m->page.n);
    lx_text_str(&t, "\tsub="); lx_text_u32(&t, m->page.has_parent ? 1 : 0);
    lx_text_str(&t, "\tcur="); lx_text_u32(&t, row_current(m, row) ? 1 : 0);
    lx_text_str(&t, "\tval="); lx_text_str(&t, row_value(m, row, &value) ? value : "-");
    lx_text_str(&t, "\ttheme="); lx_text_str(&t, themes[m->theme].id);
    lx_text_str(&t, "\tlayout="); lx_text_u32(&t, themes[m->theme].layout);
    lx_text_str(&t, "\tcast="); lx_text_u32(&t, themes[m->theme].cast ? 1 : 0);
    lx_text_str(&t, "\tsafe="); lx_text_u32(&t, m->safe ? 1 : 0);
    lx_text_str(&t, "\taccent="); lx_text_str(&t, m->accent ? (m->accent == 1 ? "orange" : m->accent == 2 ? "blue" : "green") : "theme");
    lx_text_str(&t, "\tnote="); lx_text_str(&t, m->note ? m->note : "-");
    lx_text_str(&t, "\tthirds="); lx_text_u32(&t, m->values[X_THIRDS]);
    lx_text_str(&t, "\tborder="); lx_text_u32(&t, m->values[X_BORDER]);
    lx_text_str(&t, "\trec="); lx_text_u32(&t, m->values[X_RECORDING]);
    lx_text_str(&t, "\tfs="); lx_text_u32(&t, m->fullscreen ? 1 : 0);
}

/* ----------------------------------------------------------------- drawing */

static void panel(const LxPal *p, int x, int y, int w, int h)
{
    if (p->shadow) lx_round(x + p->shadow, y + p->shadow, w, h, p->radius, p->line);
    lx_round_border(x, y, w, h, p->radius, p->edge, p->panel, p->line);
}

static void text_center(int face, int cx, int y, const char *s, LxColor c)
{
    lx_text(face, cx - lx_text_w(face, s) / 2, y, s, c);
}

static void outline_rect(int x, int y, int w, int h, int t, LxColor c)
{
    lx_rect(x, y, w, t, c);
    lx_rect(x, y + h - t, w, t, c);
    lx_rect(x, y, t, h, c);
    lx_rect(x + w - t, y, t, h, c);
}

/* Small 20 px pictograms for the category rail. */
static void icon(uint8_t tab, int cx, int cy, LxColor c)
{
    switch (tab) {
    case 0: /* camera */
        outline_rect(cx - 10, cy - 6, 20, 14, 2, c);
        lx_rect(cx - 4, cy - 9, 8, 3, c);
        lx_ring(cx, cy + 1, 4, 2, c);
        break;
    case 1: /* quick menu */
        outline_rect(cx - 9, cy - 9, 18, 18, 2, c);
        lx_rect(cx - 9, cy - 4, 18, 2, c);
        lx_rect(cx - 4, cy - 4, 2, 13, c);
        break;
    case 2: /* top bar */
        outline_rect(cx - 10, cy - 7, 20, 14, 2, c);
        lx_rect(cx - 8, cy - 5, 16, 3, c);
        break;
    case 3: /* touch tab */
        outline_rect(cx - 6, cy - 10, 12, 20, 2, c);
        lx_rect(cx - 3, cy - 6, 6, 2, c);
        lx_rect(cx - 3, cy - 2, 6, 2, c);
        lx_circle(cx, cy + 6, 1, c);
        break;
    case 4: /* monitor aids */
        outline_rect(cx - 10, cy - 7, 20, 14, 2, c);
        lx_rect(cx - 4, cy - 7, 1, 14, c);
        lx_rect(cx + 3, cy - 7, 1, 14, c);
        lx_rect(cx - 10, cy - 1, 20, 1, c);
        break;
    case 5: /* viewfinder */
        lx_rect(cx - 10, cy - 8, 5, 2, c); lx_rect(cx - 10, cy - 8, 2, 5, c);
        lx_rect(cx + 5, cy - 8, 5, 2, c); lx_rect(cx + 8, cy - 8, 2, 5, c);
        lx_rect(cx - 10, cy + 6, 5, 2, c); lx_rect(cx - 10, cy + 3, 2, 5, c);
        lx_rect(cx + 5, cy + 6, 5, 2, c); lx_rect(cx + 8, cy + 3, 2, 5, c);
        lx_circle(cx, cy, 2, c);
        break;
    default: /* look */
        lx_ring(cx, cy, 5, 2, c);
        lx_rect(cx - 1, cy - 10, 2, 3, c); lx_rect(cx - 1, cy + 7, 2, 3, c);
        lx_rect(cx - 10, cy - 1, 3, 2, c); lx_rect(cx + 7, cy - 1, 3, 2, c);
        break;
    }
}

static void badge(const LxPal *p, int right, int y, const char *text, LxColor fg, LxColor fill, LxColor border)
{
    int w = lx_text_w(LX_FACE_R13, text) + 18;
    lx_round_border(right - w, y + 11, w, 22, 11, p->outline ? 2 : 1, fill, border);
    lx_text(LX_FACE_R13, right - w + 9, y + 13, text, fg);
}

#define VALUE_MAX 158

static int value_w(const char *text)
{
    int w = lx_text_w(LX_FACE_R13, text);
    return w > VALUE_MAX ? VALUE_MAX : w;
}

/* Right-aligned value text inside the value column. */
static void value_text(int right, int y, int max_w, const char *text, LxColor c)
{
    int w = lx_text_w(LX_FACE_R13, text);
    if (w > max_w) lx_text_fit(LX_FACE_R13, right - max_w, y + 13, max_w, text, c);
    else lx_text(LX_FACE_R13, right - w, y + 13, text, c);
}

/* Width the control area needs, so the label can be clipped before it collides with it. */
static int control_width(const LxMenu *m, const LxPal *p, LxRow row)
{
    const char *text;
    int sw = p->outline ? 46 : 42;
    if (row.kind == LX_ROW_EXT) {
        const LxExt *e = &ext[row.ref];
        if (e->type == EXT_TOGGLE) return sw + 8 + lx_text_w(LX_FACE_R13, m->values[row.ref] ? "开" : "关");
        if (e->type == EXT_CHOICE) return lx_text_w(LX_FACE_R13, e->options[m->values[row.ref]]) + 40;
        if (e->type == EXT_ACTION) return lx_text_w(LX_FACE_R13, "进入") + 26;
        if (e->type == EXT_MENU) return (row_value(m, row, &text) ? value_w(text) : 0) + 26;
        return lx_text_w(LX_FACE_R13, "规划中") + 30;
    }
    if (row.kind == LX_ROW_BACK) return lx_text_w(LX_FACE_R13, "返回") + 26;
    if (row.kind == LX_ROW_THEME) return 68 + (row_current(m, row) ? 50 : 0);
    if (m->page.has_parent && !row_has_kids(row)) return row_current(m, row) ? lx_text_w(LX_FACE_R13, "当前") + 30 : 0;
    if (row_has_kids(row)) return (row_value(m, row, &text) ? value_w(text) : 0) + 26;
    return row_value(m, row, &text) ? value_w(text) + 12 : lx_text_w(LX_FACE_R13, "未接入") + 30;
}

static void draw_control(const LxMenu *m, const LxPal *p, LxRow row, int right, int y, bool selected, int max_val)
{
    LxColor fg = selected && p->sel_fill ? p->ink : p->text;
    LxColor dim = selected && p->sel_fill ? p->ink : p->muted;
    const char *text;
    if (row.kind == LX_ROW_EXT) {
        const LxExt *e = &ext[row.ref];
        if (e->type == EXT_TOGGLE) {
            bool on = m->values[row.ref];
            int sw = p->outline ? 46 : 42, sh = p->outline ? 28 : 24;
            lx_round(right - sw, y + (ROW_H - sh) / 2, sw, sh, sh / 2, on ? p->accent : p->sw_off);
            if (p->outline) lx_ring(right - sw + sh / 2, y + ROW_H / 2, sh / 2, 2, p->line);
            int kx = right - sw + (on ? sw - sh + 1 : 1);
            lx_circle(kx + sh / 2 - 1, y + ROW_H / 2, sh / 2 - 4, lx_rgb(0xffffff));
            if (p->outline) lx_ring(kx + sh / 2 - 1, y + ROW_H / 2, sh / 2 - 4, 2, p->line);
            lx_text(LX_FACE_R13, right - sw - 8 - lx_text_w(LX_FACE_R13, on ? "开" : "关"), y + 13, on ? "开" : "关", dim);
            return;
        }
        if (e->type == EXT_CHOICE) {
            text = e->options[m->values[row.ref]];
            int w = lx_text_w(LX_FACE_R13, text);
            lx_text(LX_FACE_R13, right - 12 - w, y + 13, text, fg);
            lx_text(LX_FACE_R13, right - 12 - w - 16, y + 13, "‹", dim);
            lx_text(LX_FACE_R13, right - 6, y + 13, "›", dim);
            return;
        }
        if (e->type == EXT_ACTION) {
            lx_text(LX_FACE_R13, right - 12 - lx_text_w(LX_FACE_R13, "进入"), y + 13, "进入", dim);
            lx_text(LX_FACE_R13, right - 8, y + 13, "›", dim);
            return;
        }
        if (e->type == EXT_MENU) {
            row_value(m, row, &text);
            value_text(right - 14, y, max_val, text, fg);
            lx_text(LX_FACE_R13, right - 8, y + 13, "›", dim);
            return;
        }
        badge(p, right, y, "规划中", p->faint, p->outline ? lx_rgb(0xffffff) : p->panel, p->line);
        return;
    }
    if (row.kind == LX_ROW_BACK) {
        lx_text(LX_FACE_R13, right - 12 - lx_text_w(LX_FACE_R13, "返回"), y + 13, "返回", dim);
        lx_text(LX_FACE_R13, right - 8, y + 13, "›", dim);
        return;
    }
    if (row.kind == LX_ROW_THEME) {
        const LxTheme *t = &themes[row.ref];
        const uint32_t sw[4] = {t->bg, t->panel, t->accent, t->text};
        int x = right - 12 - (row_current(m, row) ? 50 : 0) - 4 * 17 + 3;
        for (int i = 0; i < 4; i++, x += 17) {
            lx_circle(x + 7, y + ROW_H / 2, 8, lx_rgb(sw[i]));
            lx_ring(x + 7, y + ROW_H / 2, 8, 1, p->line);
        }
        if (row_current(m, row)) badge(p, right, y, "当前", p->text, p->panel2, p->accent);
        return;
    }
    if (m->page.has_parent && !row_has_kids(row)) {
        if (row_current(m, row)) badge(p, right, y, "当前", p->text, p->panel2, p->accent);
        return;
    }
    if (row_has_kids(row)) {
        if (row_value(m, row, &text)) value_text(right - 14, y, max_val, text, fg);
        lx_text(LX_FACE_R13, right - 8, y + 13, "›", dim);
        return;
    }
    if (row_value(m, row, &text)) value_text(right - 12, y, max_val, text, fg);
    else badge(p, right, y, "未接入", p->faint, p->outline ? lx_rgb(0xffffff) : p->panel, p->line);
}

static void draw_row(const LxMenu *m, const LxPal *p, LxRow row, int x, int y, int w, bool selected)
{
    LxColor label = p->text;
    if (selected) {
        if (p->sel_fill) {
            lx_round(x + 3, y + 3, w, ROW_H, p->row_radius, p->line);
            lx_round(x, y, w, ROW_H, p->row_radius, p->accent);
            label = p->ink;
        } else {
            if (p->solid_focus) lx_round(x, y, w, ROW_H, p->row_radius, p->focus);
            else lx_blend(x, y, w, ROW_H, p->focus, p->focus_a);
            lx_round(x, y + 9, 4, ROW_H - 18, 2, p->bar);
        }
    }
    if (row.kind == LX_ROW_EXT && ext[row.ref].type == EXT_PLANNED) label = p->muted;
    int ctl = control_width(m, p, row);
    int left = row.kind == LX_ROW_BACK ? 28 : 16;
    int avail = w - left - ctl - 10;
    if (avail < 56) avail = 56;
    const char *text = row_label(row);
    int face = selected ? LX_FACE_B17 : LX_FACE_R17;
    lx_text_fit(face, x + left, y + 12, avail, text, selected && p->sel_fill ? p->ink : label);
    if (row.kind == LX_ROW_BACK) lx_text(LX_FACE_R13, x + 14, y + 13, "‹", p->faint);
    if (row.kind == LX_ROW_NODE && node_of(row).n == LX_NONE && lx_text_w(face, text) + 32 <= avail) {
        int bx = x + left + lx_text_w(face, text) + 6;
        lx_round_border(bx, y + 16, 26, 16, 4, 1, p->panel, p->line);
        lx_text(LX_FACE_R13, bx + 4, y + 15, "EN", p->faint);
    }
    int max_val = w - left - 56 - 10 - 26;
    if (max_val > VALUE_MAX) max_val = VALUE_MAX;
    draw_control(m, p, row, x + w - 12, y, selected, max_val);
}

static int wrap(const char *s, int face, int max_w, const char **starts, int *lens, int max_lines)
{
    const LxFace *f = lx_face(face);
    int n = 0;
    const char *start = s, *p = s, *brk = s;
    int w = 0;
    while (*p && n < max_lines) {
        const char *q = p;
        uint32_t cp = lx_utf8(&q);
        int adv = lx_glyph(f, cp)[4];
        if (w + adv > max_w && p > start) {
            const char *cut = brk > start ? brk : p;
            starts[n] = start;
            lens[n] = (int)(cut - start);
            n++;
            start = cut;
            while (*start == ' ') start++;
            p = brk = start;
            w = 0;
            continue;
        }
        w += adv;
        p = q;
        if (cp == ' ' || cp > 0x7F) brk = p;
    }
    if (*start && n < max_lines) { starts[n] = start; lens[n] = (int)(p - start); n++; }
    return n;
}

static void draw_wrapped(int face, int x, int y, int max_w, int line_h, const char *s, LxColor c, int max_lines)
{
    const char *starts[4];
    int lens[4];
    char buf[256];
    int n = wrap(s, face, max_w, starts, lens, max_lines);
    for (int i = 0; i < n; i++) {
        int len = lens[i] < (int)sizeof buf - 1 ? lens[i] : (int)sizeof buf - 1;
        lx_memcpy(buf, starts[i], (size_t)len);
        buf[len] = 0;
        lx_text(face, x, y + i * line_h, buf, c);
    }
}

static void describe(const LxMenu *m, LxRow row, LxText *title, LxText *d, const char **src, const char **id)
{
    *id = "";
    if (row.kind == LX_ROW_EXT) {
        const LxExt *e = &ext[row.ref];
        lx_text_str(title, tab_name(m->page.tab)); lx_text_str(title, " · "); lx_text_str(title, e->label);
        lx_text_str(d, e->desc);
        *src = e->src;
        return;
    }
    if (row.kind == LX_ROW_THEME) {
        lx_text_str(title, tab_name(m->page.tab)); lx_text_str(title, " · "); lx_text_str(title, themes[row.ref].name);
        lx_text_str(d, "切换整套菜单外观。主题是一组独立定义，替换 device/src/lxmenu.c 里的定义并重新构建即可。");
        *src = "主题定义：device/src/lxmenu.c";
        return;
    }
    if (row.kind == LX_ROW_BACK) {
        lx_text_str(title, m->page.title);
        lx_text_str(d, "返回上一级菜单。");
        *src = "MC8223X_allmenu.xml";
        return;
    }
    LxNode n = node_of(row);
    const char *value;
    bool has_value = row_value(m, row, &value);
    bool sub = n.f != LX_NONE && lx_streq(lx_native_str(n.f), "submenu");
    lx_text_str(title, m->page.has_parent ? m->page.title : tab_name(m->page.tab));
    lx_text_str(title, " · ");
    lx_text_str(title, row_label(row));
    if (n.nk) {
        lx_text_str(d, sub ? "原厂子页面，共 " : "原厂功能，共 ");
        lx_text_u32(d, n.nk);
        lx_text_str(d, sub ? " 项。" : " 个选项。");
        lx_text_str(d, has_value ? "采集值：" : "采集时没有当前值。");
        if (has_value) { lx_text_str(d, value); lx_text_str(d, "。"); }
    } else if (m->page.has_parent) {
        if (n.ct != LX_NONE) {
            lx_text_str(d, "控制命令：setsetting "); lx_text_str(d, lx_native_str(n.ct)); lx_text_str(d, "="); lx_text_str(d, lx_native_str(n.cv));
            if (n.c2 != LX_NONE) { lx_text_str(d, "，"); lx_text_str(d, lx_native_str(n.ct)); lx_text_str(d, "2="); lx_text_str(d, lx_native_str(n.c2)); }
            lx_text_str(d, "。");
        }
        if (row_current(m, row)) lx_text_str(d, "采集时为当前值。");
        if (n.ct == LX_NONE && !row_current(m, row)) lx_text_str(d, "原厂功能。");
    } else {
        lx_text_str(d, sub ? "原厂子页面。" : "原厂功能。");
        if (n.f != LX_NONE && !sub && !lx_streq(lx_native_str(n.f), "select")) { lx_text_str(d, "类型："); lx_text_str(d, lx_native_str(n.f)); lx_text_str(d, "。"); }
        if (n.ct != LX_NONE) {
            lx_text_str(d, "控制命令：setsetting "); lx_text_str(d, lx_native_str(n.ct)); lx_text_str(d, "="); lx_text_str(d, lx_native_str(n.cv));
            lx_text_str(d, "。");
        }
        lx_text_str(d, has_value ? "采集值：" : "采集时没有当前值。");
        if (has_value) { lx_text_str(d, value); lx_text_str(d, "。"); }
    }
    *src = n.n != LX_NONE ? "MC8223X_allmenu.xml · 中文名称 · 未接入" : "MC8223X_allmenu.xml · 英文名称 · 未接入";
    static char idbuf[96];
    LxText ti;
    lx_text_init(&ti, idbuf, sizeof idbuf);
    lx_text_str(&ti, "menu_item_id_");
    lx_text_str(&ti, lx_native_str(n.id));
    *id = idbuf;
}

/* Character strip for the SpongeBob theme: RGBA bitmaps built by tools/gen_assets.py. */
static void draw_cast(int right_x, int bottom_y)
{
    const uint8_t *b = lx_cast_blob();
    if (!b || b[0] != 'L' || b[1] != 'X' || b[2] != 'C' || b[3] != 'V') return;
    uint32_t count = (uint32_t)b[4] | ((uint32_t)b[5] << 8) | ((uint32_t)b[6] << 16) | ((uint32_t)b[7] << 24);
    if (!count || count > 16) return;
    int total = 0;
    for (uint32_t i = 0; i < count; i++) {
        const uint8_t *e = b + 8 + i * 8;
        total += ((int)e[0] | ((int)e[1] << 8)) + 5;
    }
    total -= 5;
    int x = right_x - total;
    if (x < 0) return;
    for (uint32_t i = 0; i < count; i++) {
        const uint8_t *e = b + 8 + i * 8;
        int w = e[0] | ((int)e[1] << 8), h = e[2] | ((int)e[3] << 8);
        uint32_t off = (uint32_t)e[4] | ((uint32_t)e[5] << 8) | ((uint32_t)e[6] << 16) | ((uint32_t)e[7] << 24);
        lx_rgba(b + off, w, h, x, bottom_y - h);
        x += w + 5;
    }
}

static void draw_view(LxMenu *m, const LxPal *p, int x, int y, int w, int h)
{
    lx_round(x, y, w, h, p->radius, lx_rgb(0x000000));
    LxFrame frame = {960, 540, m->values[X_RECORDING] ? LX_RECORDING : LX_IDLE};
    if (lx_enable(&m->core, thirds.id, m->values[X_THIRDS]) && lx_enable(&m->core, rec_border.id, m->values[X_BORDER])) lx_render(&m->core, frame);
    for (size_t i = 0; i < m->core.count; i++) {
        const LxLayer *layer = &m->core.slots[i].layer;
        for (size_t j = 0; j < layer->count; j++) {
            LxRect r = layer->rects[j];
            int rx = x + r.x * w / 960, ry = y + r.y * h / 540, rw = r.w * w / 960, rh = r.h * h / 540;
            if (rw < 1) rw = 1;
            if (rh < 1) rh = 1;
            lx_blend(rx, ry, rw, rh, lx_rgb(r.rgba >> 8), (uint8_t)r.rgba);
        }
    }
    text_center(LX_FACE_R13, x + w / 2, y + h / 2 - 10, "实时画面未接入", p->faint);
}

void lx_menu_render(LxMenu *m)
{
    LxPal p;
    palette(m, &p);
    lx_clear(p.bg);

    /* Camera-UI mode: the camera OSD keeps the top ~52px and bottom ~72px bands.
     * Drop our header/footer and place the three panels between those bands so the
     * camera OSD no longer covers menu text. The dark bands keep white OSD glyphs legible. */
    int main_y = m->safe ? 62 : MAIN_Y;
    int main_h = MAIN_H;
    LxColor band = lx_rgb(0x08090b);
    if (m->safe) {
        lx_rect(0, 0, LX_W, main_y, band);
        lx_rect(0, main_y + main_h, LX_W, LX_H - main_y - main_h, band);
    }
    if (m->fullscreen) {
        if (m->safe) draw_view(m, &p, 0, main_y, LX_W, main_h);
        else {
            draw_view(m, &p, 0, 50, LX_W, 540);
            text_center(LX_FACE_R13, LX_W / 2, 12, "全屏预览 · 按 f 返回菜单", p.faint);
        }
        return;
    }

    /* Panel positions come from the theme: 0 rail|list|preview, 1 rail|preview|list,
       2 preview|list|rail, 3 list|preview|rail. */
    int rail_x = RAIL_X, list_x = LIST_X, pv_x = PV_X;
    if (themes[m->theme].layout == 1) { pv_x = RAIL_X + RAIL_W + 8; list_x = pv_x + PV_W + 8; }
    else if (themes[m->theme].layout == 2) { pv_x = RAIL_X; list_x = pv_x + PV_W + 8; rail_x = list_x + LIST_W + 8; }
    else if (themes[m->theme].layout == 3) { list_x = RAIL_X; pv_x = list_x + LIST_W + 8; rail_x = pv_x + PV_W + 8; }

    /* header (hidden in OSD-safe mode: the camera OSD owns that band) */
    if (!m->safe) {
        lx_rect(0, HEAD_H - 1, LX_W, 1, p.line);
        if (p.outline) lx_round_border(22, 17, 6, 30, 3, 2, p.accent, p.line); else lx_round(22, 17, 6, 30, 3, p.accent);
        lx_text(LX_FACE_B22, 40, 12, "Lumix Core", p.text);
        lx_text(LX_FACE_R13, 40, 42, "功能底座 · 设备端", p.muted);
        const char *tag = "离线演示 · 未连接机身";
        int tw = lx_text_w(LX_FACE_R13, tag) + 24;
        int tag_x = LX_W - 22 - tw;
        lx_round_border(tag_x, 19, tw, 26, 13, p.outline ? 2 : 1, p.outline ? lx_rgb(0xffffff) : p.panel, p.line);
        lx_text(LX_FACE_R13, tag_x + 12, 22, tag, p.muted);
        if (themes[m->theme].cast) draw_cast(tag_x - 12, 60);
    }

    /* category rail: group headers with counts, one filled tile for the current category */
    panel(&p, rail_x, main_y, RAIL_W, main_h);
    int ry = main_y + p.edge + 6;
    for (uint8_t i = 0; i < TABS; i++) {
        if (i == 0 || i == TABS_NATIVE) {
            char group[64];
            LxText gt;
            lx_text_init(&gt, group, sizeof group);
            lx_text_str(&gt, i == 0 ? "原厂功能" : "扩展功能");
            lx_text_str(&gt, " ");
            lx_text_u32(&gt, i == 0 ? TABS_NATIVE : TABS_EXT);
            lx_text_str(&gt, " 类");
            lx_text(LX_FACE_R13, rail_x + 12, ry + 4, group, p.muted);
            int gw = lx_text_w(LX_FACE_R13, group);
            lx_rect(rail_x + 12 + gw + 6, ry + 12, RAIL_W - 24 - gw - 6, 1, p.line);
            ry += GROUP_HEAD_H;
        }
        bool on = i == m->page.tab;
        int tx = rail_x + 6, twi = RAIL_W - 12;
        if (on) {
            if (p.shadow) lx_round(tx + p.shadow, ry + p.shadow, twi, TAB_H, p.row_radius, p.line);
            lx_round(tx, ry, twi, TAB_H, p.row_radius, p.accent);
        } else if (p.outline) {
            lx_round_border(tx, ry, twi, TAB_H, p.row_radius, 2, p.panel, p.line);
        }
        icon(i, tx + 22, ry + TAB_H / 2, on ? p.ink : p.muted);
        lx_text(on ? LX_FACE_B17 : LX_FACE_R17, tx + 42, ry + (TAB_H - 20) / 2, tab_name(i), on ? p.ink : p.text);
        ry += TAB_H + 2;
    }

    /* option list */
    panel(&p, list_x, main_y, LIST_W, main_h);
    int inner_y = main_y + p.edge, inner_h = main_h - 2 * p.edge;
    int rows_y = inner_y + LIST_HEAD_H, rows_h = inner_h - LIST_HEAD_H;
    int content = m->page.n * ROW_H + 16;
    int focus_top = m->page.focus * ROW_H;
    if (focus_top - 8 < m->scroll) m->scroll = focus_top - 8;
    if (focus_top + ROW_H > m->scroll + rows_h - 8) m->scroll = focus_top + ROW_H - rows_h + 8;
    if (m->scroll > content - rows_h) m->scroll = content - rows_h;
    if (m->scroll < 0) m->scroll = 0;
    int row_x = list_x + p.edge + 8, row_w = LIST_W - 2 * p.edge - 16;

    /* Category strip: always shows where you are, independent of scrolling. */
    char head[200], hcount[48];
    LxText ht, hc;
    lx_text_init(&ht, head, sizeof head);
    lx_text_init(&hc, hcount, sizeof hcount);
    lx_text_str(&ht, m->page.has_parent ? m->page.title : tab_name(m->page.tab));
    lx_text_u32(&hc, m->page.has_parent ? m->page.n - 1 : m->page.n);
    lx_text_str(&hc, " 项");
    int count_w = lx_text_w(LX_FACE_R13, hcount);
    lx_text_fit(LX_FACE_B17, row_x + 2, inner_y + 10, row_w - count_w - 14, head, p.text);
    lx_text(LX_FACE_R13, row_x + row_w - count_w, inner_y + 13, hcount, p.muted);
    lx_rect(row_x + 2, inner_y + LIST_HEAD_H - 8, row_w - 4, 1, p.line);

    lx_clip_set(list_x + p.edge, rows_y, LIST_W - 2 * p.edge, rows_h); /* rows never leave the panel */
    for (uint16_t i = 0; i < m->page.n; i++) {
        int y = rows_y + 8 + i * ROW_H - m->scroll;
        if (y + ROW_H <= rows_y || y >= rows_y + rows_h) continue;
        draw_row(m, &p, m->page.rows[i], row_x, y, row_w, i == m->page.focus);
    }
    lx_clip_reset();
    if (content > rows_h) {
        int th = rows_h * rows_h / content, ty = rows_y + 8 + (rows_h - th - 16) * m->scroll / (content - rows_h);
        lx_round(list_x + LIST_W - 6, ty, 3, th, 2, p.line);
    }
    if (m->note && m->ticks < m->note_until) {
        int nw = lx_text_w(LX_FACE_R13, m->note) + 28;
        int nx = list_x + (LIST_W - nw) / 2, ny = main_y + main_h - 42;
        if (p.shadow) lx_round(nx + 3, ny + 3, nw, 30, 15, p.line);
        lx_round_border(nx, ny, nw, 30, 15, p.outline ? 3 : 0, p.accent, p.line);
        lx_text(LX_FACE_R13, nx + 14, ny + 5, m->note, p.ink);
    }

    /* viewfinder column */
    bool recording = m->values[X_RECORDING];
    lx_text(LX_FACE_R13, pv_x, main_y + 2, "取景预览", p.muted);
    lx_text(LX_FACE_R13, pv_x + 66, main_y + 2, "960 × 540 · 设备端", p.faint);
    const char *chip = recording ? "录制中" : "待机";
    int cw = lx_text_w(LX_FACE_R13, chip) + 34;
    lx_round_border(pv_x + PV_W - cw, main_y, cw, 24, 12, p.outline ? 2 : 1, p.outline ? lx_rgb(0xffffff) : p.panel2, p.line);
    lx_circle(pv_x + PV_W - cw + 13, main_y + 12, 3, recording ? lx_rgb(0xff3945) : p.faint);
    lx_text(LX_FACE_R13, pv_x + PV_W - cw + 22, main_y + 2, chip, recording ? lx_rgb(0xff8f96) : p.muted);
    int fy = main_y + 32, fh = PV_W * 9 / 16;
    if (p.shadow) lx_round(pv_x + p.shadow, fy + p.shadow, PV_W, fh, p.radius, p.line);
    draw_view(m, &p, pv_x, fy, PV_W, fh);
    if (p.edge > 1) outline_rect(pv_x, fy, PV_W, fh, p.edge, p.line);

    /* description panel */
    int iy = fy + fh + 8, ih = main_y + main_h - iy;
    panel(&p, pv_x, iy, PV_W, ih);
    char title[200], desc[640];
    LxText tt, dd;
    const char *src, *id;
    lx_text_init(&tt, title, sizeof title);
    lx_text_init(&dd, desc, sizeof desc);
    describe(m, m->page.rows[m->page.focus], &tt, &dd, &src, &id);
    int tx = pv_x + p.edge + 16, ty = iy + p.edge + 12, tw2 = PV_W - 2 * p.edge - 32 - 146 - 14;
    lx_text_fit(LX_FACE_B17, tx, ty, tw2, title, p.text);
    int dy = ty + 28;
    draw_wrapped(LX_FACE_R13, tx, dy, tw2, 20, desc, p.muted, 4);
    lx_text_fit(LX_FACE_R13, tx, dy + 4 * 20 + 4, tw2, src, p.faint);
    lx_text_fit(LX_FACE_R13, tx, dy + 4 * 20 + 24, tw2, id, p.faint);

    /* status tiles */
    char tiles[3][2][48];
    LxText tl, tv;
    for (int i = 0; i < 3; i++) { lx_text_init(&tl, tiles[i][0], sizeof tiles[i][0]); lx_text_init(&tv, tiles[i][1], sizeof tiles[i][1]); }
    if (m->page.tab < TABS_NATIVE) {
        lx_text_init(&tl, tiles[0][0], sizeof tiles[0][0]);
        lx_text_init(&tv, tiles[0][1], sizeof tiles[0][1]);
        LxTab nt;
        lx_native_tab(m->page.tab, &nt);
        lx_text_str(&tl, "原厂条目"); lx_text_u32(&tv, nt.count); lx_text_str(&tv, " 项");
        lx_text_init(&tl, tiles[1][0], sizeof tiles[1][0]); lx_text_str(&tl, "已接入");
        lx_text_init(&tv, tiles[1][1], sizeof tiles[1][1]); lx_text_str(&tv, "0");
        lx_text_init(&tl, tiles[2][0], sizeof tiles[2][0]); lx_text_str(&tl, "采集值");
        lx_text_init(&tv, tiles[2][1], sizeof tiles[2][1]); lx_text_u32(&tv, nt.captured); lx_text_str(&tv, " 项");
    } else {
        lx_text_init(&tl, tiles[0][0], sizeof tiles[0][0]);
        lx_text_init(&tv, tiles[0][1], sizeof tiles[0][1]);
        size_t rects = 0;
        for (size_t i = 0; i < m->core.count; i++) rects += m->core.slots[i].layer.count;
        lx_text_str(&tl, "录制状态"); lx_text_str(&tv, recording ? "录制中" : "待机");
        lx_text_init(&tl, tiles[1][0], sizeof tiles[1][0]); lx_text_str(&tl, "启用插件");
        lx_text_init(&tv, tiles[1][1], sizeof tiles[1][1]); lx_text_u32(&tv, m->values[X_THIRDS] + m->values[X_BORDER]); lx_text_str(&tv, " / 2");
        lx_text_init(&tl, tiles[2][0], sizeof tiles[2][0]); lx_text_str(&tl, "叠加指令");
        lx_text_init(&tv, tiles[2][1], sizeof tiles[2][1]); lx_text_u32(&tv, (uint32_t)rects); lx_text_str(&tv, " 条");
    }
    int sx = pv_x + PV_W - p.edge - 16 - 146, sy = iy + (ih - 3 * 32 - 12) / 2;
    for (int i = 0; i < 3; i++) {
        int y = sy + i * 38;
        lx_round_border(sx, y, 146, 32, 8, p.outline ? 2 : 0, p.panel2, p.line);
        lx_text(LX_FACE_R13, sx + 11, y + 6, tiles[i][0], p.muted);
        int vw = lx_text_w(LX_FACE_R13, tiles[i][1]);
        lx_text(LX_FACE_R13, sx + 146 - 11 - vw, y + 6, tiles[i][1], p.text);
    }

    /* footer (hidden in OSD-safe mode) */
    if (!m->safe) {
        lx_rect(0, LX_H - FOOT_H, LX_W, 1, p.line);
        const char *keys[] = {"↑", "↓", "选择", "←", "→", "调整", "SET", 0, "确认", "MENU", 0, "返回", "f", 0, "全屏"};
        int kx = 22, foot_y = LX_H - FOOT_H;
        for (unsigned i = 0; i < sizeof keys / sizeof keys[0]; i += 3) {
            for (int k = 0; k < 2 && keys[i + k]; k++) {
                int kw = lx_text_w(LX_FACE_R13, keys[i + k]) + 12;
                lx_round_border(kx, foot_y + 12, kw, 20, 5, p.outline ? 2 : 1, p.outline ? lx_rgb(0xffffff) : p.panel, p.line);
                lx_text(LX_FACE_R13, kx + 6, foot_y + 12, keys[i + k], p.text);
                kx += kw + 4;
            }
            lx_text(LX_FACE_R13, kx, foot_y + 13, keys[i + 2], p.muted);
            kx += lx_text_w(LX_FACE_R13, keys[i + 2]) + 16;
        }
        char count[96];
        LxText tc;
        lx_text_init(&tc, count, sizeof count);
        lx_text_str(&tc, "已启用 "); lx_text_u32(&tc, m->values[X_THIRDS] + m->values[X_BORDER]); lx_text_str(&tc, " / 2 项插件 · 原厂 ");
        lx_text_u32(&tc, lx_native_items()); lx_text_str(&tc, " 项未接入");
        lx_text(LX_FACE_R13, LX_W - 22 - lx_text_w(LX_FACE_R13, count), LX_H - FOOT_H + 13, count, p.faint);
    }
}
