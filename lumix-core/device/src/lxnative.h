#ifndef LXNATIVE_H
#define LXNATIVE_H
#include "lx.h"

#define LX_NONE 0xFFFF

typedef struct {
    uint16_t id, n, e, f, ct, cv, c2, v; /* string ids; LX_NONE when absent */
    uint8_t has_x, x;                    /* captured enable flag */
    uint16_t first, nk, size;            /* first child, child count, subtree size (pre-order) */
} LxNode;

typedef struct {
    uint16_t name, tag, first, n;
    uint32_t count, captured;
} LxTab;

bool lx_native_init(void);
uint32_t lx_native_tabs(void);
uint32_t lx_native_items(void);
void lx_native_tab(uint32_t i, LxTab *out);
void lx_native_node(uint32_t i, LxNode *out);
const char *lx_native_str(uint16_t i);
#endif
