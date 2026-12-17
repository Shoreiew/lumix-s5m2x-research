/* camhost.c -- macOS host harness for camcore: simulated RTOS + /proc, and a
 * mock DFS server operating directly on an exFAT image file. For offline tests. */
#include "camcore.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <time.h>

#define IMG_SECTORS_GUARD 0
static int g_img = -1;
static u64 g_img_len = 0;

/* PA registry for mock DMA buffers */
#define MAXMAP 64
static void *g_va[MAXMAP];
static u64 g_pa[MAXMAP];
static int g_nmap = 0;

/* simulated state */
static u8 *g_pool;
static u32 g_clock;
static u64 g_sim_sec;
static u64 g_lt[8];

static void sim_init(void) {
    g_pool = (u8 *)calloc(1, 43 * 4096);
    for (int i = 0; i < 508; i++) {
        u8 *p = g_pool + 0x2B0 + i * 0x150;
        u32 tid = 0x01000000u | (u32)(i + 3);
        memcpy(p + 0x10, &tid, 4);
        char nm[9]; snprintf(nm, sizeof(nm), "TSK%04d", i + 3);
        memcpy(p + 0x140, nm, 8);
        u32 aff = (i % 3 == 0) ? 1 : (i % 3 == 1 ? 2 : 4);
        memcpy(p + 0x148, &aff, 4);
        p[0x40] = 10;
        u32 sz = 0x6000; memcpy(p + 0x38, &sz, 4);
        u64 entry = 0x1D5E6580ULL; memcpy(p + 0x28, &entry, 8);
        u64 top = 0x117D80000ULL; u64 sp = top - (u64)(i % 2000); memcpy(p + 0x118, &top, 8); memcpy(p + 0x120, &sp, 8);
        u32 a = 1000 + (u32)(i % 7) * 10; u32 b = 0;
        memcpy(p + 0x108, &a, 4); memcpy(p + 0x10c, &b, 4);
    }
    const char *names[3] = {"TSK1002", "TSK2003", "TSK4004"};
    u32 affs[3] = {1, 2, 4};
    for (int k = 0; k < 3; k++) {
        u8 *p = g_pool + 0x2B0 + (128 + k) * 0x150;
        memcpy(p + 0x140, names[k], 8);
        memcpy(p + 0x148, &affs[k], 4);
        u32 a = 1000; memcpy(p + 0x108, &a, 4);
    }
    g_clock = 10000;
    g_sim_sec = 0;
    g_lt[0] = 3; g_lt[1] = 0; g_lt[2] = 2; g_lt[3] = 95;
}
static void sim_step(void) {
    g_sim_sec++;
    g_clock += 1000;
    for (int i = 0; i < 508; i++) {
        u8 *p = g_pool + 0x2B0 + i * 0x150;
        u32 a; memcpy(&a, p + 0x108, 4);
        u32 inc = (i == 128) ? 400 : (i == 129 ? 700 : (i == 130 ? 800 : 10 + (u32)(i % 5)));
        a += inc; memcpy(p + 0x108, &a, 4);
    }
    g_lt[0] += 3; g_lt[2] += 2; g_lt[3] += 95;
}

static int g_prepare_calls = 0;
static void be_prepare(void *ctx) { (void)ctx; if (g_prepare_calls++ > 0) sim_step(); }

static u64 be_pa_of(void *ctx, void *va) {
    (void)ctx;
    for (int i = 0; i < g_nmap; i++) if (g_va[i] == va) return g_pa[i];
    if (g_nmap >= MAXMAP) return 0;
    g_va[g_nmap] = va; g_pa[g_nmap] = 0x400000000ULL + (u64)g_nmap * 0x1000 + ((u64)va & 0xfff);
    return g_pa[g_nmap++];
}
static void *lookup_pa(u64 pa) {
    for (int i = 0; i < g_nmap; i++) if (g_pa[i] == pa) return g_va[i];
    return NULL;
}

static int be_xfer(void *ctx, const u8 *req, u8 *resp) {
    (void)ctx;
    memset(resp, 0, 0xd0);
    u32 magic; memcpy(&magic, req + 0, 4);
    u32 op; memcpy(&op, req + 0x10, 4);
    u32 dev; memcpy(&dev, req + 0x18, 4);
    if (magic != 1) return -1;
    resp[0] = 2;
    memcpy(resp + 0x0c, &op, 4);
    u16 status = 0;
    if (op == 0x53 || op == 0x54) {
        status = 0;
    } else if (op == 0x57) {
        u16 geo = 0x0200; memcpy(resp + 0x20, &geo, 2);
    } else if (op == 0x55 || op == 0x56) {
        u64 pa; memcpy(&pa, req + 0x20, 8);
        u32 bytes; memcpy(&bytes, req + 0x28, 4);
        u32 sector; memcpy(&bytes, req + 0x28, 4); memcpy(&sector, req + 0x2c, 4);
        void *buf = lookup_pa(pa);
        if (!buf || bytes != 512) status = 1;
        else {
            off_t off = (off_t)sector * 512;
            if ((u64)off + 512 > g_img_len) status = 2;
            else if (op == 0x55) { if (pread(g_img, buf, 512, off) != 512) status = 3; }
            else { if (pwrite(g_img, buf, 512, off) != 512) status = 4; }
        }
    } else status = 0x7f;
    memcpy(resp + 0xc0, &status, 2);
    (void)dev;
    return 0;
}

static int be_proc_read(void *ctx, const char *path, char *out, int cap) {
    (void)ctx;
    if (strcmp(path, "/proc/stat") == 0)
        return snprintf(out, cap, "cpu  %llu %llu %llu %llu 0 0 0 0 0 0\n", g_lt[0], g_lt[1], g_lt[2], g_lt[3]);
    if (strcmp(path, "/proc/meminfo") == 0)
        return snprintf(out, cap,
            "MemTotal:         134468 kB\nMemFree:           61000 kB\nMemAvailable:      86000 kB\n"
            "Buffers:              64 kB\nCached:            20000 kB\nSwapTotal:             0 kB\nSwapFree:              0 kB\n"
            "AnonPages:          5000 kB\nSlab:               4000 kB\nCmaFree:           16000 kB\n");
    if (strcmp(path, "/proc/loadavg") == 0)
        return snprintf(out, cap, "0.50 0.40 0.30 2/86 12345\n");
    if (strcmp(path, "/proc/uptime") == 0)
        return snprintf(out, cap, "%llu.00 %llu.00\n", g_sim_sec, g_sim_sec);
    return -1;
}
static void be_now(void *ctx, i64 *sec, long *nsec) {
    (void)ctx;
    *sec = 1797325200LL + (i64)g_sim_sec; *nsec = 0;
}
static void be_sleep(void *ctx, int ms) {
    (void)ctx;
    struct timespec ts = {ms / 1000, (long)(ms % 1000) * 1000000L};
    nanosleep(&ts, NULL);
}
static void be_clean(void *ctx, void *buf, int len) { (void)ctx; (void)buf; (void)len; }
static void be_inval(void *ctx, void *buf, int len) { (void)ctx; (void)buf; (void)len; }
static void be_log(void *ctx, const char *s) { (void)ctx; fputs(s, stdout); }

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: camhost <image> [duration=10] [interval_ms=100] [taskwin=1]\n"); return 2; }
    g_img = open(argv[1], O_RDWR);
    if (g_img < 0) { perror("open image"); return 2; }
    g_img_len = (u64)lseek(g_img, 0, SEEK_END);
    int duration = argc > 2 ? atoi(argv[2]) : 10;
    int interval = argc > 3 ? atoi(argv[3]) : 100;
    int taskwin = argc > 4 ? atoi(argv[4]) : 1;
    sim_init();
    Backend b; memset(&b, 0, sizeof(b));
    b.xfer = be_xfer; b.pa_of = be_pa_of; b.proc_read = be_proc_read; b.now = be_now;
    b.prepare = be_prepare; b.sleep_ms = be_sleep; b.clock = (volatile u8 *)&g_clock; b.pool = g_pool;
    b.cache_clean = be_clean; b.cache_inval = be_inval; b.log = be_log;
    int rc = camrec_run(&b, duration, interval, taskwin);
    close(g_img);
    return rc;
}
