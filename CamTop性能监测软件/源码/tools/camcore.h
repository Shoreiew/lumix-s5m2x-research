#ifndef CAMCORE_H
#define CAMCORE_H
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long i64;

/* Portable core for the SD offline recorder. All platform specifics live in
 * the Backend callbacks so the same logic can be exercised offline on macOS. */
typedef struct {
    void *ctx;
    /* Execute one 0xd0-byte DFS request; 0 on transport success. */
    int (*xfer)(void *ctx, const u8 *req, u8 *resp);
    /* Translate a host VA of one of our buffers to a DMA-visible PA. */
    u64 (*pa_of)(void *ctx, void *va);
    int (*proc_read)(void *ctx, const char *path, char *out, int cap);
    void (*now)(void *ctx, i64 *sec, long *nsec);
    void (*prepare)(void *ctx);        /* optional: advance simulated time/state */
    void (*sleep_ms)(void *ctx, int ms);
    volatile u8 *clock;                /* RTOS clock u32 at PA 0x417D29580 */
    volatile u8 *pool;                 /* RTOS pool base at PA 0x417D7D000 */
    void (*cache_clean)(void *ctx, void *buf, int len);
    void (*cache_inval)(void *ctx, void *buf, int len);
    void (*log)(void *ctx, const char *s);
} Backend;

int camrec_run(Backend *b, int duration_s, int interval_ms, int task_window_s);
void camrec_prefault(void);
#endif
