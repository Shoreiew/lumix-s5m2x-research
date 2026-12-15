/* Host harness: renders the device menu on this machine for tests and screenshots.
 *   lxhost [--assets DIR] [--keys "udlr..."] [--safe] [--out FILE.ppm]
 * Prints one tab-separated state line at start and after every key. */
#include "lxgfx.h"
#include "lxmenu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint8_t *font_data, *native_data, *cast_data;
const uint8_t *lx_font_blob(void) { return font_data; }
const uint8_t *lx_native_blob(void) { return native_data; }
const uint8_t *lx_cast_blob(void) { return cast_data; }

static uint8_t *slurp(const char *path)
{
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *p = malloc((size_t)n + 1);
    if (!p || fread(p, 1, (size_t)n, f) != (size_t)n) { fclose(f); free(p); return NULL; }
    fclose(f);
    return p;
}

static int write_ppm(const char *path)
{
    FILE *f = fopen(path, "wb");
    if (!f) return 0;
    fprintf(f, "P6\n%d %d\n255\n", LX_W, LX_H);
    fwrite(lx_fb, 1, sizeof lx_fb, f);
    fclose(f);
    return 1;
}

int main(int argc, char **argv)
{
    const char *assets = "build", *keys = NULL, *out = NULL;
    bool safe = false;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--assets") && i + 1 < argc) assets = argv[++i];
        else if (!strcmp(argv[i], "--keys") && i + 1 < argc) keys = argv[++i];
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out = argv[++i];
        else if (!strcmp(argv[i], "--safe")) safe = true;
        else { fprintf(stderr, "usage: %s [--assets DIR] [--keys KEYS] [--safe] [--out FILE.ppm]\n", argv[0]); return 2; }
    }
    char path[512];
    snprintf(path, sizeof path, "%s/font.bin", assets);
    font_data = slurp(path);
    snprintf(path, sizeof path, "%s/native.bin", assets);
    native_data = slurp(path);
    snprintf(path, sizeof path, "%s/cast.bin", assets);
    cast_data = slurp(path);
    static LxMenu menu;
    if (!font_data || !native_data || !lx_menu_init(&menu)) { fprintf(stderr, "init failed\n"); return 1; }
    if (safe) lx_menu_set_safe(&menu, true);
    char state[512];
    lx_menu_render(&menu);
    lx_menu_state(&menu, state, sizeof state);
    puts(state);
    if (out && !write_ppm(out)) { fprintf(stderr, "cannot write %s\n", out); return 1; }
    for (const char *k = keys; k && *k; k++) {
        if (!lx_menu_key(&menu, *k)) break;
        lx_menu_render(&menu);
        lx_menu_state(&menu, state, sizeof state);
        puts(state);
        if (out && !write_ppm(out)) { fprintf(stderr, "cannot write %s\n", out); return 1; }
    }
    return 0;
}
