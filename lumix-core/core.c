#include "lumix.h"

static LxSlot *lookup(LxCore *core, const char *id)
{
    for (size_t i = 0; i < core->count; i++) {
        const char *a = core->slots[i].plugin->id, *b = id;
        while (*a && *a == *b) { a++; b++; }
        if (*a == *b) return &core->slots[i];
    }
    return NULL;
}

LxStatus lx_register(LxCore *core, const LxPlugin *p)
{
    if (!core || !p || !p->id || !*p->id || !p->title || !*p->title || !p->draw)
        return LX_INVALID;
    if (p->api != LX_API) return LX_VERSION;
    if (!(p->requires & LX_OVERLAY) || (p->requires & ~core->capabilities))
        return LX_UNSUPPORTED;
    if (lookup(core, p->id)) return LX_DUPLICATE;
    if (core->count >= LX_MAX_PLUGINS) return LX_FULL;
    core->slots[core->count++] = (LxSlot){ .plugin = p };
    return LX_OK;
}

bool lx_enable(LxCore *core, const char *id, bool enabled)
{
    if (!core || !id) return false;
    LxSlot *slot = lookup(core, id);
    if (!slot) return false;
    slot->enabled = enabled;
    slot->failed = false;
    slot->layer.count = 0;
    return true;
}

static bool valid(const LxLayer *layer, LxFrame f)
{
    if (layer->count > LX_MAX_RECTS) return false;
    for (size_t i = 0; i < layer->count; i++) {
        LxRect r = layer->rects[i];
        if (!r.w || !r.h || (uint32_t)r.x + r.w > f.width ||
            (uint32_t)r.y + r.h > f.height) return false;
    }
    return true;
}

size_t lx_render(LxCore *core, LxFrame frame)
{
    size_t failures = 0;
    for (size_t i = 0; i < core->count; i++) {
        LxSlot *s = &core->slots[i];
        s->layer.count = 0;
        if (!s->enabled || !frame.width || !frame.height) continue;
        LxFrame view = frame;
        if (!(s->plugin->requires & LX_REC_STATE)) view.rec = LX_UNKNOWN;
        LxLayer pending = {0};
        if (s->plugin->draw(&view, &pending) && valid(&pending, view)) {
            s->layer = pending;
        } else {
            s->enabled = false;
            s->failed = true;
            failures++;
        }
    }
    return failures;
}
