#include "lxnative.h"

static const uint8_t *blob, *nodes, *tabs;
static uint32_t ntabs, nnodes, items;

static uint16_t rd16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static uint32_t rd32(const uint8_t *p) { return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24); }

bool lx_native_init(void)
{
    blob = lx_native_blob();
    if (!blob || blob[0] != 'L' || blob[1] != 'X' || blob[2] != 'N' || blob[3] != 'V') return false;
    nnodes = rd32(blob + 12);
    ntabs = rd32(blob + 16);
    nodes = blob + rd32(blob + 20);
    tabs = blob + rd32(blob + 24);
    items = rd32(blob + 28);
    return ntabs > 0 && nnodes > 0;
}

uint32_t lx_native_tabs(void) { return ntabs; }
uint32_t lx_native_items(void) { return items; }

/* Callers own the storage: a shared cache would be overwritten by nested lookups. */
void lx_native_tab(uint32_t i, LxTab *out)
{
    const uint8_t *p = tabs + i * 16;
    *out = (LxTab){rd16(p), rd16(p + 2), rd16(p + 4), rd16(p + 6), rd32(p + 8), rd32(p + 12)};
}

void lx_native_node(uint32_t i, LxNode *out)
{
    const uint8_t *p = nodes + i * 24;
    *out = (LxNode){rd16(p), rd16(p + 2), rd16(p + 4), rd16(p + 6), rd16(p + 8), rd16(p + 10), rd16(p + 12), rd16(p + 14),
                    p[16], p[17], rd16(p + 18), rd16(p + 20), rd16(p + 22)};
}

const char *lx_native_str(uint16_t i) { return i == LX_NONE ? "" : (const char *)(blob + 32 + i); }
