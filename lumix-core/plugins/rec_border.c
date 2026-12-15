#include "lumix.h"

static bool draw(const LxFrame *f, LxLayer *layer)
{
    if (f->rec != LX_RECORDING || f->width < 10 || f->height < 10) return true;
    const uint16_t w = f->width, h = f->height, t = 4;
    const uint32_t color = 0xff3945ff;
    layer->rects[0] = (LxRect){0, 0, w, t, color};
    layer->rects[1] = (LxRect){0, h-t, w, t, color};
    layer->rects[2] = (LxRect){0, t, t, h-2*t, color};
    layer->rects[3] = (LxRect){w-t, t, t, h-2*t, color};
    layer->count = 4;
    return true;
}

const LxPlugin rec_border = {"rec_border", "录制红框", LX_API, LX_OVERLAY | LX_REC_STATE, draw};
