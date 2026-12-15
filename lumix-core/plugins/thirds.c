#include "lumix.h"

static bool draw(const LxFrame *f, LxLayer *layer)
{
    if (f->width < 3 || f->height < 3) return true;
    for (unsigned i = 1; i <= 2; i++) {
        layer->rects[layer->count++] = (LxRect){f->width*i/3, 0, 1, f->height, 0xffffff68};
        layer->rects[layer->count++] = (LxRect){0, f->height*i/3, f->width, 1, 0xffffff68};
    }
    return true;
}

const LxPlugin thirds = {"thirds", "三分构图线", LX_API, LX_OVERLAY, draw};
