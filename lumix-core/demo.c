#include "lumix.h"
#include <stdio.h>
#include <string.h>

extern const LxPlugin thirds, rec_border;
static const LxPlugin *const plugins[] = { &thirds, &rec_border };

int main(int argc, char **argv)
{
    LxCore core = { .capabilities = LX_OVERLAY | LX_REC_STATE };
    for (size_t i = 0; i < sizeof plugins / sizeof plugins[0]; i++) {
        if (lx_register(&core, plugins[i]) != LX_OK) return 1;
    }
    if (argc == 1) {
        for (size_t i = 0; i < core.count; i++) {
            const LxPlugin *p = core.slots[i].plugin;
            printf("%s\t%s\n", p->id, p->title);
        }
        return 0;
    }
    LxFrame frame = {960, 540, LX_UNKNOWN};
    if (!strcmp(argv[1], "recording")) frame.rec = LX_RECORDING;
    else if (!strcmp(argv[1], "idle")) frame.rec = LX_IDLE;
    else if (strcmp(argv[1], "unknown")) return 2;
    for (int i = 2; i < argc; i++) {
        if (!lx_enable(&core, argv[i], true)) {
            fprintf(stderr, "Unknown plugin: %s\n", argv[i]);
            return 2;
        }
    }
    if (lx_render(&core, frame)) return 1;
    for (size_t i = 0; i < core.count; i++) {
        const LxLayer *layer = &core.slots[i].layer;
        for (size_t j = 0; j < layer->count; j++) {
            LxRect r = layer->rects[j];
            printf("%u %u %u %u %08x\n", r.x, r.y, r.w, r.h, (unsigned)r.rgba);
        }
    }
    return 0;
}
