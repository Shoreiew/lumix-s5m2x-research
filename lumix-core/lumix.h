#ifndef LUMIX_H
#define LUMIX_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum { LX_API = 1, LX_MAX_PLUGINS = 8, LX_MAX_RECTS = 16 };
enum { LX_OVERLAY = 1, LX_REC_STATE = 2 };
typedef enum { LX_UNKNOWN, LX_IDLE, LX_RECORDING } LxRec;
typedef struct { uint16_t width, height; LxRec rec; } LxFrame;

/* Coordinates are relative to the active image. RGBA is 0xRRGGBBAA. */
typedef struct { uint16_t x, y, w, h; uint32_t rgba; } LxRect;
typedef struct { LxRect rects[LX_MAX_RECTS]; size_t count; } LxLayer;
typedef struct {
    const char *id;
    const char *title;
    unsigned api, requires;
    bool (*draw)(const LxFrame *, LxLayer *);
} LxPlugin;

typedef enum { LX_OK, LX_INVALID, LX_VERSION, LX_UNSUPPORTED, LX_DUPLICATE, LX_FULL } LxStatus;
typedef struct {
    const LxPlugin *plugin;
    bool enabled, failed;
    LxLayer layer;
} LxSlot;
typedef struct {
    unsigned capabilities;
    size_t count;
    LxSlot slots[LX_MAX_PLUGINS];
} LxCore;

/* Zero-initialize with .capabilities. Descriptors must outlive the core. */
LxStatus lx_register(LxCore *core, const LxPlugin *plugin);
bool lx_enable(LxCore *core, const char *id, bool enabled);
size_t lx_render(LxCore *core, LxFrame frame); /* returns failed plugin count */
#endif
