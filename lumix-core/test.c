#include "lumix.h"
#include <assert.h>
#include <stdio.h>

extern const LxPlugin thirds, rec_border;
static unsigned calls;
static bool bad_draw(const LxFrame *f, LxLayer *layer)
{
    assert(f->rec == LX_UNKNOWN);
    calls++;
    layer->rects[0] = (LxRect){1, 1, 1, 1, 0xffffffff};
    layer->rects[1] = (LxRect){65535, 0, 1, 1, 0xffffffff};
    layer->count = calls == 2 ? LX_MAX_RECTS + 1 : 2;
    return calls != 3;
}

int main(void)
{
    LxCore c = { .capabilities = LX_OVERLAY };
    LxFrame frame = {960, 540, LX_RECORDING};
    LxPlugin bad = {"bad", "bad", LX_API + 1, LX_OVERLAY, bad_draw};
    assert(lx_register(&c, &bad) == LX_VERSION);
    assert(lx_register(&c, &rec_border) == LX_UNSUPPORTED);
    assert(lx_register(&c, NULL) == LX_INVALID);
    assert(c.count == 0);
    c.capabilities |= LX_REC_STATE;
    bad.api = LX_API;
    assert(lx_register(&c, &bad) == LX_OK);
    assert(lx_register(&c, &thirds) == LX_OK);
    assert(lx_register(&c, &thirds) == LX_DUPLICATE);
    assert(lx_register(&c, &rec_border) == LX_OK);
    assert(!lx_enable(&c, "third", true));
    assert(!lx_render(&c, frame) && !calls && !c.slots[1].layer.count);
    assert(lx_enable(&c, "thirds", true) && lx_enable(&c, "rec_border", true));
    for (unsigned n = 1; n <= 3; n++) {
        assert(lx_enable(&c, "bad", true));
        assert(lx_render(&c, frame) == 1 && calls == n);
        assert(!c.slots[0].layer.count && c.slots[0].failed && !c.slots[0].enabled);
        assert(c.slots[1].layer.count == 4 && c.slots[2].layer.count == 4);
        assert(!lx_render(&c, frame) && calls == n);
    }
    frame.rec = LX_UNKNOWN;
    assert(!lx_render(&c, frame) && !c.slots[2].layer.count);
    frame.rec = LX_IDLE;
    assert(!lx_render(&c, frame) && !c.slots[2].layer.count);
    assert(c.slots[1].layer.rects[0].x == 320 && c.slots[1].layer.rects[1].y == 180);
    assert(lx_enable(&c, "thirds", false) && !c.slots[1].layer.count);
    assert(!lx_render(&c, frame) && !c.slots[1].layer.count);
    assert(lx_enable(&c, "thirds", true));
    assert(!lx_render(&c, (LxFrame){65535, 65535, LX_RECORDING}));
    assert(!lx_render(&c, (LxFrame){0}) && !c.slots[1].layer.count && !c.slots[2].layer.count);
    printf("PASS registration, lifecycle, invalid layers, state, geometry. Core %zu bytes\n", sizeof c);
}
