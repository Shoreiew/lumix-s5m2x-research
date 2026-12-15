/* Device entry: runs on the camera's Linux (CPU3) and puts the menu on DISP ch1.
 *
 * Display path (report 412): the frame lives in a DRAM hole outside Linux's 160 MiB window,
 * DISP ch1 is pointed at it through /dev/mem, and the RTOS OSD stays on top. Nothing is written
 * to NAND or to the flash; the original DISP registers are restored on exit and a power cycle
 * clears everything.
 *
 * Keys come from the console (ttyUSI0): u d l r e b t f, q quits.
 * The menu also reads the S5M2X key state structure in RTOS RAM (see KEY_PAGE below).
 */
#include "lxgfx.h"
#include "lxmenu.h"

enum { SYS_openat = 56, SYS_read = 63, /* aarch64 generic table: openat is 56, 437 is openat2 (5.6+) */ SYS_write = 64, SYS_close = 57, SYS_fcntl = 25, SYS_mmap = 222, SYS_nanosleep = 101, SYS_exit_group = 94 };
enum { AT_FDCWD = -100, O_RDWR = 2, O_NONBLOCK = 0x800, F_SETFL = 4, PROT_READ = 1, PROT_WRITE = 2, MAP_SHARED = 1 };

#define DISP_CH1 0x16484000UL /* DISP base 0x16480000 + channel 1 * 0x4000 */
#define DISP_MAP 0x4000
#define FB_Y 0x414000000UL   /* buffer A: Y plane, C plane one MiB above (412's private buffer) */
#define FB_STRIDE 0x400000UL  /* buffer B sits four MiB above A */
#define FB_MAP (2 * FB_STRIDE)
#define FB_PITCH 1536 /* 960 bytes per row plus padding, as the firmware uses */

/* S5M2X V2.7 key state: pointer slot 0x1_1D1A7A98 -> 0x1_16D29EA0 (physical 0x416D29EA0);
 * +0 is the u32 bitmap written by keyScan. Bit names are from the app's key table
 * (analysis/360): LEFT 1, RIGHT 2, UP 4, DOWN 8, CENTER 0x10, PLAY 0x20, DISPLAY 0x40,
 * HALF 0x100, FULL 0x200, AF/AE 0x400, MOVIE 0x800, Q_MENU 0x2000, LCD_EVF 0x4000. */
#define KEY_PAGE 0x416D29000UL
#define KEY_OFF 0xEA0UL

#define R_LTRG 0x100
#define R_LIDT 0x200
#define R_LISIZE 0x208
#define R_Y 0x210
#define R_C 0x230
#define R_YPITCH 0x250
#define R_CPITCH 0x254
#define R_HSTART 0x274
#define R_LDSTA 0x800
#define R_KICK 0x1224

static long sys(long n, long a, long b, long c, long d, long e, long f)
{
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a;
    register long x1 __asm__("x1") = b;
    register long x2 __asm__("x2") = c;
    register long x3 __asm__("x3") = d;
    register long x4 __asm__("x4") = e;
    register long x5 __asm__("x5") = f;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5), "r"(x8) : "memory");
    return x0;
}

static void say(const char *s) { sys(SYS_write, 1, (long)s, (long)lx_strlen(s), 0, 0, 0); }

static void say_num(long v)
{
    char text[24];
    LxText t;
    lx_text_init(&t, text, sizeof text);
    if (v < 0) { lx_text_str(&t, "-"); lx_text_u32(&t, (uint32_t)(-v)); }
    else lx_text_u32(&t, (uint32_t)v);
    say(text);
}

/* Maps a physical range through /dev/mem; NULL when the kernel refuses. */
static void *map_physical(size_t length, int fd, uint64_t offset)
{
    long r = sys(SYS_mmap, 0, (long)length, PROT_READ | PROT_WRITE, MAP_SHARED, fd, (long)offset);
    return (r < 0 && r > -4096) ? 0 : (void *)r;
}

static void sleep_ms(int ms)
{
    long ts[2] = {ms / 1000, (ms % 1000) * 1000000L};
    sys(SYS_nanosleep, (long)ts, 0, 0, 0, 0, 0);
}

static inline uint8_t clamp8(int v) { return (uint8_t)(v < 0 ? 0 : v > 255 ? 255 : v); }

#ifdef LX_EMU_OSD
/* Emulator-only: when no camera UI runs, the model's LCD stays in its power-on state because the
 * OSD descriptor is empty. Bootstrap a fully transparent OSD so the DISP picture is shown.
 * The device build does not contain this code and never writes RTOS memory. */
#define OSD_DESC 0x415cf28e0UL
#define OSD_FRAME 0x414800000UL /* above both DISP buffers (0x414000000..0x414600000), no overlap */
#define OSD_STRIDE (LX_W * 4)
#define OSD_MAP 0x400000

/* Returns true when the camera UI owns the OSD (so the menu should use the OSD-safe layout). */
static bool emu_osd_bootstrap(int fd)
{
    /* The descriptor is not page-aligned: map its page and index from the page offset. */
    volatile uint32_t *page = map_physical(0x1000, fd, OSD_DESC & ~0xFFFUL);
    if (!page) { say("lxmenu: cannot map the OSD descriptor\n"); return true; }
    volatile uint32_t *desc = (volatile uint32_t *)((uint8_t *)page + (OSD_DESC & 0xFFF));
    uint8_t *frame = map_physical(OSD_MAP, fd, OSD_FRAME);
    if (!frame) { say("lxmenu: cannot map the OSD frame\n"); return true; }
    if (desc[1] == 6) {
        /* Already present: leave it alone unless it is the one an earlier run of this program set. */
        uint64_t pa = (uint64_t)desc[3] << 32 | desc[2];
        if (pa != OSD_FRAME) { say("lxmenu: OSD descriptor belongs to the camera UI, left untouched\n"); return true; }
        lx_memset(frame, 0, OSD_MAP);
        say("lxmenu: transparent OSD refreshed\n");
        return false;
    }
    lx_memset(frame, 0, OSD_MAP);
    desc[2] = (uint32_t)OSD_FRAME;
    desc[3] = (uint32_t)(OSD_FRAME >> 32);
    desc[4] = OSD_STRIDE;
    desc[7] = LX_W;
    desc[8] = LX_H;
    desc[1] = 6;
    say("lxmenu: transparent OSD bootstrapped (no camera UI running)\n");
    return false;
}
#endif

/* RGB frame to 8-bit Y plus interleaved CbCr, full-range BT.601 as the model decodes it. */
static void present(uint8_t *y, uint8_t *c)
{
    for (int j = 0; j < LX_H; j++) {
        const uint8_t *s = lx_fb + (size_t)j * LX_W * 3;
        uint8_t *py = y + (size_t)j * FB_PITCH, *pc = c + (size_t)j * FB_PITCH;
        for (int i = 0; i < LX_W; i += 2, s += 6) {
            int r0 = s[0], g0 = s[1], b0 = s[2], r1 = s[3], g1 = s[4], b1 = s[5];
            py[i] = clamp8((77 * r0 + 150 * g0 + 29 * b0 + 128) >> 8);
            py[i + 1] = clamp8((77 * r1 + 150 * g1 + 29 * b1 + 128) >> 8);
            int cb = 128 + (((-43 * r0 - 85 * g0 + 128 * b0 + 128) >> 8) + ((-43 * r1 - 85 * g1 + 128 * b1 + 128) >> 8)) / 2;
            int cr = 128 + (((128 * r0 - 107 * g0 - 21 * b0 + 128) >> 8) + ((128 * r1 - 107 * g1 - 21 * b1 + 128) >> 8)) / 2;
            pc[i] = clamp8(cb);
            pc[i + 1] = clamp8(cr);
        }
    }
}

/* Point DISP ch1 at a frame buffer and start a new frame. */
static void disp_point(volatile uint32_t *disp, uint64_t y_pa)
{
    disp[R_Y / 4] = (uint32_t)y_pa;
    disp[R_Y / 4 + 1] = (uint32_t)(y_pa >> 32);
    disp[R_C / 4] = (uint32_t)(y_pa + 0x100000);
    disp[R_C / 4 + 1] = (uint32_t)((y_pa + 0x100000) >> 32);
    disp[R_KICK / 4] = 1;
}

int main(void)
{
    static LxMenu menu;
    say("lxmenu: start\n");
    if (!lx_menu_init(&menu)) { say("lxmenu: init failed\n"); return 1; }
    int fd = (int)sys(SYS_openat, AT_FDCWD, (long)"/dev/mem", O_RDWR, 0, 0, 0);
    if (fd < 0) { say("lxmenu: cannot open /dev/mem, errno "); say_num(fd); say("\n"); return 1; }
    volatile uint32_t *disp = map_physical(DISP_MAP, fd, DISP_CH1);
    uint8_t *frames = map_physical(FB_MAP, fd, FB_Y);
    volatile uint32_t *keys = map_physical(0x1000, fd, KEY_PAGE);
    if (!disp || !frames) {
        say("lxmenu: mmap failed, disp=");
        say_num(disp ? 0 : -1);
        say(" frame=");
        say_num(frames ? 0 : -1);
        say("\n");
        return 1;
    }

    /* On the real camera the camera UI is always running, so default to the OSD-safe
     * layout; the emulator-only path detects whether the camera UI currently owns OSD. */
    bool camera_ui = true;
#ifdef LX_EMU_OSD
    camera_ui = emu_osd_bootstrap(fd);
#endif
    lx_menu_set_safe(&menu, camera_ui);
    say(camera_ui ? "lxmenu: OSD-safe layout (camera UI present)\n" : "lxmenu: full-screen layout (no camera UI)\n");
    uint32_t saved[5] = {disp[R_Y / 4], disp[R_Y / 4 + 1], disp[R_C / 4], disp[R_C / 4 + 1], disp[R_LTRG / 4]};
    uint64_t front = FB_Y;
    lx_menu_render(&menu);
    present(frames, frames + 0x100000);
    disp[R_LIDT / 4] = 0;
    disp[R_LIDT / 4 + 1] = 0;
    disp[R_LISIZE / 4] = ((uint32_t)LX_H << 16) | LX_W;
    disp[R_YPITCH / 4] = FB_PITCH;
    disp[R_CPITCH / 4] = FB_PITCH;
    disp[R_HSTART / 4] = 0;
    disp[R_LDSTA / 4] = 0;
    disp[R_LTRG / 4] = 1;
    disp_point(disp, front);
    say("lxmenu: on screen; keys u d l r e b t f, q quits\n");

    sys(SYS_fcntl, 0, F_SETFL, O_NONBLOCK, 0, 0, 0);
    char buf[64], state[512];
    uint32_t last_keys = 0;
    if (keys) say("lxmenu: hardware keys mapped\n"); else say("lxmenu: hardware keys unavailable\n");
    for (;;) {
        bool keep = true, changed = false;
        long n = sys(SYS_read, 0, (long)buf, (long)sizeof buf, 0, 0, 0);
        if (n > 0) {
            for (long i = 0; i < n && keep; i++) if (lx_menu_key(&menu, buf[i]) == false) keep = false;
            changed = true;
        }
        /* Poll the RTOS key bitmap on each newly pressed bit. This is read-only. */
        if (keys) {
            uint32_t word = keys[KEY_OFF / 4];
            uint32_t fresh = word & ~last_keys;
            last_keys = word;
            if (fresh) {
                static const struct { uint32_t bit; char key; } map[] = {
                    {0x0001, 'l'}, {0x0002, 'r'}, {0x0004, 'u'}, {0x0008, 'd'}, {0x0010, 'e'},
                    {0x0020, 'b'}, {0x0040, 't'}, {0x0100, 'b'}, {0x0200, 'f'}, {0x2000, 'b'}, {0x4000, 'f'},
                };
                say("hwkey "); say_num((long)fresh); say("\n");
                for (unsigned i = 0; i < sizeof map / sizeof map[0] && keep; i++)
                    if (fresh & map[i].bit) keep = lx_menu_key(&menu, map[i].key);
                changed = true;
            }
        }
        if (!changed) { sleep_ms(10); menu.ticks++; continue; }
        /* Draw into the back buffer, then switch the display to it in one step:
         * writing the buffer the display is scanning would tear the picture. */
        lx_menu_render(&menu);
        uint64_t back = front == FB_Y ? FB_Y + FB_STRIDE : FB_Y;
        present(frames + (back - FB_Y), frames + (back - FB_Y) + 0x100000);
        disp_point(disp, back);
        front = back;
        lx_menu_state(&menu, state, sizeof state);
        say(state);
        say("\n");
        if (!keep) break;
    }

    disp[R_Y / 4] = saved[0];
    disp[R_Y / 4 + 1] = saved[1];
    disp[R_C / 4] = saved[2];
    disp[R_C / 4 + 1] = saved[3];
    disp[R_LTRG / 4] = saved[4];
    disp[R_KICK / 4] = 1;
    sys(SYS_close, fd, 0, 0, 0, 0, 0);
    say("lxmenu: display restored\n");
    sys(SYS_exit_group, 0, 0, 0, 0, 0, 0);
    return 0;
}
