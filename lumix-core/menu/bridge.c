#include "lumix.h"

extern const LxPlugin thirds, rec_border;
static LxCore core = { .capabilities = LX_OVERLAY | LX_REC_STATE };

int setup(void) {
    return lx_register(&core, &thirds) == LX_OK &&
           lx_register(&core, &rec_border) == LX_OK;
}

int render(int grid, int border, int recording) {
    if (!lx_enable(&core, thirds.id, grid) || !lx_enable(&core, rec_border.id, border))
        return 0;
    LxFrame frame = {960, 540, recording ? LX_RECORDING : LX_IDLE};
    return lx_render(&core, frame) == 0;
}

// The host reads two fixed layers. Keep the memory layout private to this adapter.
const LxLayer *layer(unsigned index) {
    return index < core.count ? &core.slots[index].layer : NULL;
}
_Static_assert(sizeof(LxRect) == 12 && offsetof(LxLayer, count) == 192 && sizeof(size_t) == 4,
               "Update the browser decoder for the new layout");
