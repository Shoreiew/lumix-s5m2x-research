/* camcore.c -- portable core for the SD offline recorder (CamTop v1.3).
 *
 * Reads RTOS clock/task pool via platform-mapped cached /dev/exmem, reads Linux
 * /proc stats, resolves two placeholder files on an exFAT SD card via DFS
 * sector reads, and appends CamTop-compatible CSV directly into those files.
 * All platform I/O is behind the Backend callbacks in camcore.h. */
#include "camcore.h"

/* ---------- constants ---------- */
#define POOL_PA_BASE   0x417D7D000ULL
#define POOL_OFFSET    0x2B0u
#define SLOT_SIZE      0x150u
#define SLOT_COUNT     508
#define IDLE_OFF0      0xAAB0u          /* 0x417D87AB0 - POOL_PA_BASE */
#define CLOCK_PA       0x417D29580ULL

#define LIVE_HEADER "time,uptime_s,linux_busy_pct,linux_mem_pct,linux_mem_avail_kb,linux_mem_total_kb,load1,load5,load15,threads,running,rtos_cpu0_pct,rtos_cpu1_pct,rtos_cpu2_pct,rtos_clock_before,rtos_clock_after,idle0,idle1,idle2,mem_free_kb,mem_buffers_kb,mem_cached_kb,swap_total_kb,swap_free_kb,anon_kb,slab_kb,cma_free_kb,note\n"
#define TASK_HEADER "window_id,window_start,window_end,linux_busy_pct,linux_mem_pct,clock_delta,slot,TID,name,core,priority,a_ticks,b_ticks,busy_pct,stack_used,stack_size,idle,stale,entry,status\n"

#define DIRBUF_SIZE 262144
#define MAX_EXTENTS 64

static u8 g_io[4096] __attribute__((aligned(4096)));
static u8 g_dir[DIRBUF_SIZE] __attribute__((aligned(4096)));
static u8 g_fat[512] __attribute__((aligned(4096)));
static u32 g_fat_lba = 0xFFFFFFFFu;

/* ---------- tiny helpers (no libc) ---------- */
void *memcpy(void *d, const void *s, unsigned long n) { u8 *a = (u8 *)d; const u8 *b = (const u8 *)s; for (unsigned long i = 0; i < n; i++) a[i] = b[i]; return d; }
void *memset(void *d, int c, unsigned long n) { u8 *a = (u8 *)d; for (unsigned long i = 0; i < n; i++) a[i] = (u8)c; return d; }
void *memmove(void *d, const void *s, unsigned long n) { u8 *a = (u8 *)d; const u8 *b = (const u8 *)s; if (a < b) { for (unsigned long i = 0; i < n; i++) a[i] = b[i]; } else { for (unsigned long i = n; i > 0; i--) a[i - 1] = b[i - 1]; } return d; }
static int slen(const char *s) { int n = 0; while (s[n]) n++; return n; }
static void scopy(char *d, const char *s, int cap) { int i = 0; while (s[i] && i + 1 < cap) { d[i] = s[i]; i++; } d[i] = 0; }
static int seq(const char *a, const char *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }
static void mzero(void *p, int n) { u8 *q = (u8 *)p; for (int i = 0; i < n; i++) q[i] = 0; }
static u32 rd32(const u8 *p) { return (u32)p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24; }
static u64 rd64(const u8 *p) { return (u64)rd32(p) | (u64)rd32(p + 4) << 32; }

typedef struct { char *p; int cap; int len; } Out;
static void oc(Out *o, char c) { if (o->len + 1 < o->cap) { o->p[o->len++] = c; o->p[o->len] = 0; } }
static void os(Out *o, const char *s) { while (*s) oc(o, *s++); }
static void ou(Out *o, u64 v) {
    char b[24]; int i = 0;
    if (!v) { oc(o, '0'); return; }
    while (v) { b[i++] = (char)('0' + v % 10); v /= 10; }
    while (i) oc(o, b[--i]);
}
static void oi(Out *o, i64 v) { if (v < 0) { oc(o, '-'); ou(o, (u64)(-v)); } else ou(o, (u64)v); }
/* print value*10^dec / 10^scale with fixed decimals, rounding */
static void ofix(Out *o, u64 scaled, int decimals) {
    u64 div = 1; for (int i = 0; i < decimals; i++) div *= 10;
    ou(o, scaled / div); oc(o, '.');
    u64 frac = scaled % div;
    char b[12]; for (int i = decimals - 1; i >= 0; i--) { b[i] = (char)('0' + frac % 10); frac /= 10; }
    for (int i = 0; i < decimals; i++) oc(o, b[i]);
}
static void ohex(Out *o, u64 v, int digits) {
    static const char h[] = "0123456789abcdef";
    for (int i = digits - 1; i >= 0; i--) oc(o, h[(v >> (4 * i)) & 15]);
}
static int slog2(u32 v) { int n = 0; while (v > 1) { v >>= 1; n++; } return n; }

static void iso_time(i64 sec, long nsec, char *out) {
    i64 z = sec / 86400, sod = sec % 86400;
    if (sod < 0) { sod += 86400; z--; }
    z += 719468;
    i64 era = (z >= 0 ? z : z - 146096) / 146097;
    u64 doe = (u64)(z - era * 146097);
    u64 yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    i64 y = (i64)yoe + era * 400;
    u64 doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    u64 mp = (5 * doy + 2) / 153;
    u64 d = doy - (153 * mp + 2) / 5 + 1;
    u64 m = mp < 10 ? mp + 3 : mp - 9;
    y += (m <= 2);
    Out o = {out, 40, 0};
    ou(&o, (u64)y); oc(&o, '-');
    if (m < 10) oc(&o, '0'); ou(&o, m); oc(&o, '-');
    if (d < 10) oc(&o, '0'); ou(&o, d); oc(&o, 'T');
    int hh = (int)(sod / 3600), mm = (int)((sod % 3600) / 60), ss = (int)(sod % 60);
    int ms = (int)(nsec / 1000000);
    if (hh < 10) oc(&o, '0'); ou(&o, (u64)hh); oc(&o, ':');
    if (mm < 10) oc(&o, '0'); ou(&o, (u64)mm); oc(&o, ':');
    if (ss < 10) oc(&o, '0'); ou(&o, (u64)ss); oc(&o, '.');
    if (ms < 100) oc(&o, '0'); if (ms < 10) oc(&o, '0'); ou(&o, (u64)ms);
    oc(&o, 'Z');
}

/* ---------- DFS request/response ---------- */
static int dfs_op(Backend *b, u8 op, u32 dev, u64 pa, u32 arg1, u32 arg2, u8 *resp) {
    u8 req[0xd0] __attribute__((aligned(8)));
    mzero(req, sizeof(req));
    req[0x00] = 1;
    req[0x10] = op;
    req[0x18] = (u8)dev;
    req[0x20] = (u8)pa; req[0x21] = (u8)(pa >> 8); req[0x22] = (u8)(pa >> 16); req[0x23] = (u8)(pa >> 24);
    req[0x24] = (u8)(pa >> 32); req[0x25] = (u8)(pa >> 40); req[0x26] = (u8)(pa >> 48); req[0x27] = (u8)(pa >> 56);
    req[0x28] = (u8)arg1; req[0x29] = (u8)(arg1 >> 8); req[0x2a] = (u8)(arg1 >> 16); req[0x2b] = (u8)(arg1 >> 24);
    req[0x2c] = (u8)arg2; req[0x2d] = (u8)(arg2 >> 8); req[0x2e] = (u8)(arg2 >> 16); req[0x2f] = (u8)(arg2 >> 24);
    u64 self = (u64)req;
    for (int i = 0; i < 8; i++) req[0xc0 + i] = (u8)(self >> (8 * i));
    if (resp) mzero(resp, 0xd0);
    if (b->xfer(b->ctx, req, resp) != 0) return -1;
    if (!resp) return 0;
    if (rd32(resp) != 2) return -2;
    if (rd32(resp + 0x0c) != op) return -3;
    if ((u16)(resp[0xc0] | (resp[0xc1] << 8)) != 0) return -4;
    return 0;
}
static int dfs_open(Backend *b, u32 dev) { u8 r[0xd0]; return dfs_op(b, 0x53, dev, 0, 0, 0, r); }
static int dfs_close(Backend *b, u32 dev) { u8 r[0xd0]; return dfs_op(b, 0x54, dev, 0, 0, 0, r); }
static int dfs_geo(Backend *b, u32 dev, u8 *out16) {
    u8 r[0xd0];
    int rc = dfs_op(b, 0x57, dev, 0, 0, 0, r);
    if (rc == 0 && out16) for (int i = 0; i < 16; i++) out16[i] = r[0x20 + i];
    return rc;
}
static int dfs_read512(Backend *b, u32 dev, u32 lba, void *buf) {
    u64 pa = b->pa_of(b->ctx, buf);
    if (!pa) return -1;
    u8 r[0xd0];
    int rc = dfs_op(b, 0x55, dev, pa, 512, lba, r);
    if (rc != 0) return rc;
    if (b->cache_inval) b->cache_inval(b->ctx, buf, 512);
    return 0;
}
static int dfs_write512(Backend *b, u32 dev, u32 lba, const void *buf) {
    u64 pa = b->pa_of(b->ctx, (void *)buf);
    if (!pa) return -1;
    if (b->cache_clean) b->cache_clean(b->ctx, (void *)buf, 512);
    u8 r[0xd0];
    return dfs_op(b, 0x56, dev, pa, 512, lba, r);
}

/* ---------- exFAT resolver ---------- */
typedef struct { int n; u32 lba[MAX_EXTENTS]; u32 secs[MAX_EXTENTS]; u64 size; } FileMap;

static u32 g_part_start, g_fat_off, g_heap_off, g_cluster_count, g_root_cluster, g_spc;
static u32 g_cluster_bytes;

static int fat_next(Backend *b, u32 dev, u32 cl, u32 *out) {
    u32 lba = g_part_start + g_fat_off + (cl * 4) / 512;
    u32 off = (cl * 4) % 512;
    if (lba != g_fat_lba) {
        if (dfs_read512(b, dev, lba, g_fat) != 0) return -1;
        g_fat_lba = lba;
    }
    *out = rd32(g_fat + off);
    return 0;
}
static u32 cluster_lba(u32 cl) { return g_part_start + g_heap_off + (cl - 2) * g_spc; }

static int exfat_mount(Backend *b, u32 dev) {
    if (dfs_read512(b, dev, 0, g_io) != 0) return -1;
    g_part_start = 0;
    if (g_io[510] == 0x55 && g_io[511] == 0xAA) {
        for (int i = 0; i < 4; i++) {
            u8 *e = g_io + 446 + 16 * i;
            u8 t = e[4];
            if (t == 0x07 || t == 0x0B || t == 0x0C) { g_part_start = rd32(e + 8); if (g_part_start) break; }
        }
    }
    if (dfs_read512(b, dev, g_part_start, g_io) != 0) return -2;
    if (g_io[3] != 'E' || g_io[4] != 'X' || g_io[5] != 'F' || g_io[6] != 'A' || g_io[7] != 'T') return -3;
    g_fat_off = rd32(g_io + 80);
    g_heap_off = rd32(g_io + 88);
    g_cluster_count = rd32(g_io + 92);
    g_root_cluster = rd32(g_io + 96);
    u32 bps_shift = g_io[108], spc_shift = g_io[109];
    if (bps_shift != 9 || spc_shift > 12) return -4;
    g_spc = 1u << spc_shift;
    g_cluster_bytes = 512u << spc_shift;
    g_fat_lba = 0xFFFFFFFFu;
    return 0;
}

static int exfat_find(Backend *b, u32 dev, const char *want, FileMap *fm) {
    mzero(fm, sizeof(*fm));
    /* read root directory cluster chain into g_dir */
    int dir_len = 0;
    u32 cl = g_root_cluster;
    u32 seen = 0;
    while (cl >= 2 && cl < g_cluster_count + 2 && dir_len + (int)g_cluster_bytes <= DIRBUF_SIZE && seen++ < 4096) {
        for (u32 s = 0; s < g_spc; s++) {
            if (dfs_read512(b, dev, cluster_lba(cl) + s, g_dir + dir_len + s * 512) != 0) return -1;
        }
        dir_len += (int)g_cluster_bytes;
        u32 nxt = 0;
        if (fat_next(b, dev, cl, &nxt) != 0) return -1;
        if (nxt >= 0xFFFFFFF8) break;
        cl = nxt;
    }
    int pos = 0;
    while (pos + 32 <= dir_len) {
        u8 *e = g_dir + pos;
        u8 type = e[0];
        if (type == 0) break;
        if (type != 0x85) { pos += 32; continue; }
        int nsec = e[1];
        if (nsec < 2 || pos + (nsec + 1) * 32 > dir_len) { pos += 32; continue; }
        u8 *stream = 0;
        for (int k = 1; k <= nsec; k++) {
            u8 *s = e + 32 * k;
            if (s[0] == 0xC0) { stream = s; break; }
        }
        if (!stream) { pos += 32 * (nsec + 1); continue; }
        int name_len = stream[3];
        u8 flags = stream[1];
        u32 first_cl = rd32(stream + 20);
        u64 data_len = rd64(stream + 24);
        char name[260];
        int nl = 0;
        for (int k = 1; k <= nsec && nl < name_len && nl < 259; k++) {
            u8 *s = e + 32 * k;
            if (s[0] != 0xC1) continue;
            for (int j = 0; j < 15 && nl < name_len; j++) name[nl++] = (char)s[2 + 2 * j];
        }
        name[nl] = 0;
        if (nl == slen(want)) {
            int eq = 1;
            for (int i = 0; i < nl; i++) {
                char a = name[i], w = want[i];
                if (a >= 'a' && a <= 'z') a -= 32;
                if (w >= 'a' && w <= 'z') w -= 32;
                if (a != w) { eq = 0; break; }
            }
            if (eq) {
                /* build extents */
                u32 need_cl = (u32)((data_len + g_cluster_bytes - 1) / g_cluster_bytes);
                u32 c = first_cl;
                u32 got = 0;
                while (got < need_cl && c >= 2 && c < g_cluster_count + 2 && fm->n < MAX_EXTENTS) {
                    u32 lba = cluster_lba(c);
                    if (fm->n > 0 && fm->lba[fm->n - 1] + fm->secs[fm->n - 1] == lba) fm->secs[fm->n - 1] += g_spc;
                    else { fm->lba[fm->n] = lba; fm->secs[fm->n] = g_spc; fm->n++; }
                    got++;
                    if (got >= need_cl) break;
                    if (flags & 2) c++;
                    else {
                        u32 nxt = 0;
                        if (fat_next(b, dev, c, &nxt) != 0) return -1;
                        if (nxt >= 0xFFFFFFF8) break;
                        c = nxt;
                    }
                }
                fm->size = data_len;
                return fm->n > 0 ? 0 : -1;
            }
        }
        pos += 32 * (nsec + 1);
    }
    return -2;
}

/* ---------- CSV writer over file extents ---------- */
typedef struct {
    FileMap map;
    u64 flushed;
    u8 buf[512] __attribute__((aligned(4096)));
    int fill;
    int overflow;
    int error;
} Writer;

static int lba_for(FileMap *m, u64 sector_idx, u32 *lba) {
    u64 acc = 0;
    for (int i = 0; i < m->n; i++) {
        u64 s = m->secs[i];
        if (sector_idx < acc + s) { *lba = m->lba[i] + (u32)(sector_idx - acc); return 0; }
        acc += s;
    }
    return -1;
}
static void writer_init(Writer *w, FileMap *m) { mzero(w, sizeof(*w)); w->map = *m; }
static int writer_flush(Backend *b, Writer *w, u32 dev) {
    if (w->error) return -1;
    u32 lba = 0;
    if (lba_for(&w->map, w->flushed / 512, &lba) != 0) { w->overflow = 1; return -1; }
    for (int i = w->fill; i < 512; i++) w->buf[i] = 0;
    int rc = dfs_write512(b, dev, lba, w->buf);
    if (rc != 0) { w->error = 1; return rc; }
    w->flushed += 512;
    w->fill = 0;
    return 0;
}
static void writer_put(Backend *b, Writer *w, u32 dev, const char *s, int n) {
    if (w->overflow || w->error) return;
    if (w->flushed + (u64)w->fill + (u64)n > w->map.size) { w->overflow = 1; return; }
    int i = 0;
    while (i < n) {
        int room = 512 - w->fill;
        int take = n - i < room ? n - i : room;
        for (int k = 0; k < take; k++) w->buf[w->fill + k] = (u8)s[i + k];
        w->fill += take; i += take;
        if (w->fill == 512) { if (writer_flush(b, w, dev) != 0) return; }
    }
}
static void writer_puts(Backend *b, Writer *w, u32 dev, const char *s) { writer_put(b, w, dev, s, slen(s)); }

/* ---------- sampling ---------- */
typedef struct {
    u64 ticks[8]; int have_ticks;
    u64 bars[8];
    u64 mem_total, mem_avail, mem_free, buffers, cached, swap_total, swap_free, anon, slab, cma_free;
    u64 load1, load5, load15;
    int running, threads;
    char uptime[16];
    int have_mem;
} LinuxS;

typedef struct { u32 a, b; u64 sum; } IdleC;
typedef struct { u32 clock; IdleC idle[3]; } RtosS;

typedef struct {
    int valid; u32 tid; char name[9]; u32 aff; u8 pri; u32 status;
    u64 entry, size, used; u32 a, b;
} TaskSlot;
typedef struct { u32 clock; TaskSlot s[SLOT_COUNT]; } TaskSnap;

static const char *skip_sp(const char *p) { while (*p == ' ' || *p == '\t') p++; return p; }
static const char *parse_u64(const char *p, u64 *v) {
    p = skip_sp(p);
    u64 n = 0; int any = 0;
    while (*p >= '0' && *p <= '9') { n = n * 10 + (u64)(*p - '0'); p++; any = 1; }
    if (any) *v = n;
    return p;
}
static const char *parse_u64_tok(const char *p, u64 *v, char *tok, int cap) {
    p = skip_sp(p);
    int i = 0;
    while (*p && *p != ' ' && *p != '\t' && *p != '\n') { if (tok && i + 1 < cap) tok[i++] = *p; p++; }
    if (tok) tok[i] = 0;
    *v = 0;
    for (int j = 0; j < i; j++) if (tok[j] >= '0' && tok[j] <= '9') *v = *v * 10 + (u64)(tok[j] - '0');
    return p;
}
/* parse "1.23" to hundredths */
static const char *parse_hundredths(const char *p, u64 *v) {
    p = skip_sp(p);
    u64 whole = 0; int any = 0;
    while (*p >= '0' && *p <= '9') { whole = whole * 10 + (u64)(*p - '0'); p++; any = 1; }
    u64 frac = 0; int fd = 0;
    if (*p == '.') {
        p++;
        while (*p >= '0' && *p <= '9' && fd < 2) { frac = frac * 10 + (u64)(*p - '0'); p++; fd++; any = 1; }
    }
    while (fd < 2) { frac *= 10; fd++; }
    *v = whole * 100 + frac;
    (void)any;
    return p;
}

static int read_proc(Backend *b, const char *path, char *out, int cap) {
    int n = b->proc_read(b->ctx, path, out, cap - 1);
    if (n < 0) return -1;
    out[n < cap - 1 ? n : cap - 1] = 0;
    return 0;
}

static void parse_linux(Backend *b, LinuxS *L, int prev_ok) {
    char tmp[4096];
    mzero(L, sizeof(*L));
    if (read_proc(b, "/proc/stat", tmp, sizeof(tmp)) == 0) {
        const char *p = tmp;
        while (*p == ' ') p++;
        if (p[0] == 'c' && p[1] == 'p' && p[2] == 'u' && p[3] == ' ') {
            p += 4;
            u64 vals[10]; int n = 0;
            for (int i = 0; i < 10; i++) {
                const char *q = parse_u64(p, &vals[i]);
                if (q == p) break;
                p = q; n++;
            }
            if (n >= 4) {
                for (int i = 0; i < 8; i++) L->ticks[i] = i < n ? vals[i] : 0;
                L->have_ticks = 1;
            }
        }
    }
    if (read_proc(b, "/proc/meminfo", tmp, sizeof(tmp)) == 0) {
        int got = 0;
        const char *p = tmp;
        while (*p) {
            const char *eol = p; while (*eol && *eol != '\n') eol++;
            u64 v = 0; const char *q = p;
            int keylen = (int)(eol - p);
            if (keylen > 0) {
                if (keylen >= 9 && p[0] == 'M' && p[1] == 'e' && p[2] == 'm') {
                    if (p[3] == 'T' && p[4] == 'o' && p[5] == 't') { q = parse_u64(p + 9, &v); L->mem_total = v; got++; }
                    else if (p[3] == 'A' && p[4] == 'v') { q = parse_u64(p + 13, &v); L->mem_avail = v; got++; }
                    else if (p[3] == 'F' && p[4] == 'r') { q = parse_u64(p + 8, &v); L->mem_free = v; got++; }
                } else if (keylen >= 8 && p[0] == 'B' && p[1] == 'u') { q = parse_u64(p + 8, &v); L->buffers = v; }
                else if (keylen >= 7 && p[0] == 'C' && p[1] == 'a' && p[2] == 'c') { q = parse_u64(p + 7, &v); L->cached = v; }
                else if (keylen >= 9 && p[0] == 'S' && p[1] == 'w' && p[2] == 'a' && p[3] == 'p') {
                    if (p[4] == 'T') { q = parse_u64(p + 10, &v); L->swap_total = v; }
                    else if (p[4] == 'F') { q = parse_u64(p + 9, &v); L->swap_free = v; }
                } else if (keylen >= 9 && p[0] == 'A' && p[1] == 'n' && p[2] == 'o') { q = parse_u64(p + 10, &v); L->anon = v; }
                else if (keylen >= 4 && p[0] == 'S' && p[1] == 'l' && p[2] == 'a') { q = parse_u64(p + 5, &v); L->slab = v; }
                else if (keylen >= 7 && p[0] == 'C' && p[1] == 'm' && p[2] == 'a') { q = parse_u64(p + 8, &v); L->cma_free = v; }
            }
            (void)q;
            p = *eol ? eol + 1 : eol;
        }
        L->have_mem = L->mem_total > 0;
    }
    if (read_proc(b, "/proc/loadavg", tmp, sizeof(tmp)) == 0) {
        const char *p = tmp;
        p = parse_hundredths(p, &L->load1);
        p = parse_hundredths(p, &L->load5);
        p = parse_hundredths(p, &L->load15);
        p = skip_sp(p);
        u64 r = 0;
        p = parse_u64(p, &r);
        L->running = (int)r;
        if (*p == '/') { u64 t = 0; parse_u64(p + 1, &t); L->threads = (int)t; }
    }
    if (read_proc(b, "/proc/uptime", tmp, sizeof(tmp)) == 0) {
        u64 dummy = 0;
        parse_u64_tok(tmp, &dummy, L->uptime, sizeof(L->uptime));
    }
    (void)prev_ok;
}

static void sample_rtos(Backend *b, RtosS *R) {
    R->clock = b->clock ? *(volatile u32 *)b->clock : 0;
    for (int i = 0; i < 3; i++) {
        volatile u8 *p = b->pool + IDLE_OFF0 + i * SLOT_SIZE;
        R->idle[i].a = *(volatile u32 *)(p + 0x108);
        R->idle[i].b = *(volatile u32 *)(p + 0x10c);
        R->idle[i].sum = (u64)R->idle[i].a + R->idle[i].b;
    }
}

static u64 lane_delta(u32 now, u32 old) { return now >= old ? (u64)(now - old) : (u64)now + (1ULL << 32) - old; }

static int name_eq(const char *a, const char *b) {
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}
static void read_name(volatile u8 *p, char *out) {
    int i = 0;
    for (; i < 8; i++) {
        u8 c = p[0x140 + i];
        if (!c) break;
        out[i] = (c >= 32 && c < 127) ? (char)c : '?';
    }
    out[i] = 0;
}

static void sample_tasks(Backend *b, TaskSnap *T) {
    T->clock = b->clock ? *(volatile u32 *)b->clock : 0;
    for (int i = 0; i < SLOT_COUNT; i++) {
        volatile u8 *p = b->pool + POOL_OFFSET + (u32)i * SLOT_SIZE;
        TaskSlot *s = &T->s[i];
        mzero(s, sizeof(*s));
        u32 tid = *(volatile u32 *)(p + 0x10);
        s->tid = (u32)tid;
        if ((tid >> 24) != 1 || (tid & 0xFFFF) != (u32)(i + 3)) { s->valid = 0; continue; }
        s->valid = 1;
        read_name(p, s->name);
        if (!s->name[0]) {
            /* fallback name TSK#### */
            Out o = {s->name, 9, 0};
            os(&o, "TSK");
            u32 v = tid & 0xFFFF;
            char b[8]; int k = 0;
            while (v) { b[k++] = (char)('0' + v % 10); v /= 10; }
            while (k) oc(&o, b[--k]);
            if (!s->name[0]) { os(&o, "0"); }
        }
        s->aff = *(volatile u32 *)(p + 0x148);
        s->pri = p[0x40];
        s->status = *(volatile u32 *)(p + 0x20);
        s->entry = *(volatile u64 *)(p + 0x28);
        u32 sz = *(volatile u32 *)(p + 0x38);
        s->size = sz;
        u64 top = *(volatile u64 *)(p + 0x118);
        u64 sp = *(volatile u64 *)(p + 0x120);
        if (top && sp && sp <= top && top - sp <= sz) s->used = top - sp; else s->used = ~0ULL;
        s->a = *(volatile u32 *)(p + 0x108);
        s->b = *(volatile u32 *)(p + 0x10c);
    }
}

/* ---------- formatting rows ---------- */
static int linux_busy_bp(LinuxS *cur, LinuxS *prev) {
    if (!cur->have_ticks || !prev->have_ticks) return -1;
    u64 d[8]; u64 sum = 0;
    for (int i = 0; i < 8; i++) {
        if (cur->ticks[i] < prev->ticks[i]) return -1;
        d[i] = cur->ticks[i] - prev->ticks[i];
        sum += d[i];
    }
    if (sum == 0) return -1;
    u64 busy = sum - d[3] - d[4];
    return (int)((busy * 10000ULL + sum / 2) / sum);
}
static int linux_mem_bp(LinuxS *L) {
    if (!L->have_mem || !L->mem_total || L->mem_avail > L->mem_total) return -1;
    u64 used = L->mem_total - L->mem_avail;
    return (int)((used * 10000ULL + L->mem_total / 2) / L->mem_total);
}

typedef struct {
    i64 sec; long nsec; char iso[32];
    LinuxS L; RtosS R;
    int busy_bp;      /* Linux busy for this interval */
    int mem_bp;
    u64 dt;           /* rtos clock delta since previous sample */
    int rtos_ok;
    int cpu_bp[3];    /* RTOS busy basis points */
} LiveRow;

static void fmt_opt_bp(Out *o, int bp) { if (bp < 0) { } else ofix(o, (u64)bp, 2); }
static void fmt_opt_pct3(Out *o, u64 ticks, u64 dt, int ok) {
    if (!ok || dt == 0) return;
    ofix(o, (ticks * 100000ULL + dt / 2) / dt, 3);
}

static void live_row_text(LiveRow *r, RtosS *prevR, char *out, int cap) {
    Out o = {out, cap, 0};
    os(&o, r->iso); oc(&o, ',');
    os(&o, r->L.uptime[0] ? r->L.uptime : "");
    oc(&o, ',');
    fmt_opt_bp(&o, r->busy_bp); oc(&o, ',');
    fmt_opt_bp(&o, r->mem_bp); oc(&o, ',');
    if (r->L.have_mem) ou(&o, r->L.mem_avail); oc(&o, ',');
    if (r->L.have_mem) ou(&o, r->L.mem_total); oc(&o, ',');
    ofix(&o, r->L.load1, 2); oc(&o, ','); ofix(&o, r->L.load5, 2); oc(&o, ','); ofix(&o, r->L.load15, 2); oc(&o, ',');
    oi(&o, r->L.threads); oc(&o, ','); oi(&o, r->L.running); oc(&o, ',');
    for (int i = 0; i < 3; i++) { fmt_opt_bp(&o, r->cpu_bp[i]); oc(&o, ','); }
    ou(&o, prevR ? prevR->clock : 0); oc(&o, ','); ou(&o, r->R.clock); oc(&o, ',');
    for (int i = 0; i < 3; i++) { ou(&o, r->R.idle[i].sum); oc(&o, ','); }
    ou(&o, r->L.mem_free); oc(&o, ','); ou(&o, r->L.buffers); oc(&o, ','); ou(&o, r->L.cached); oc(&o, ',');
    ou(&o, r->L.swap_total); oc(&o, ','); ou(&o, r->L.swap_free); oc(&o, ','); ou(&o, r->L.anon); oc(&o, ',');
    ou(&o, r->L.slab); oc(&o, ','); ou(&o, r->L.cma_free); oc(&o, ',');
    os(&o, "camrec\n");
}

static int task_window_write(Backend *b, Writer *tw, u32 dev, int wid, TaskSnap *prev, TaskSnap *cur,
                             const char *iso_start, const char *iso_end, int linux_bp, int mem_bp) {
    u32 dt = cur->clock - prev->clock;
    if (dt == 0 || dt > 0x80000000u) return 0;
    u64 dt64 = dt;
    char line[512];
    for (int i = 0; i < SLOT_COUNT; i++) {
        TaskSlot *a = &prev->s[i], *c = &cur->s[i];
        if (!a->valid || !c->valid || a->tid != c->tid) continue;
        int stale = !name_eq(a->name, c->name);
        u64 da = lane_delta(c->a, a->a);
        u64 db = lane_delta(c->b, a->b);
        u64 ticks = da + db;
        int busy_ok = !stale && ticks <= dt64 + dt64 / 2 && dt64 > 0;
        Out o = {line, sizeof(line), 0};
        oi(&o, wid); oc(&o, ',');
        os(&o, iso_start); oc(&o, ',');
        os(&o, iso_end); oc(&o, ',');
        fmt_opt_bp(&o, linux_bp); oc(&o, ',');
        fmt_opt_bp(&o, mem_bp); oc(&o, ',');
        ou(&o, dt64); oc(&o, ',');
        oi(&o, i); oc(&o, ',');
        ou(&o, c->tid & 0xFFFF); oc(&o, ',');
        os(&o, c->name); oc(&o, ',');
        if (c->aff == 1) os(&o, "CPU0"); else if (c->aff == 2) os(&o, "CPU1");
        else if (c->aff == 4) os(&o, "CPU2"); else if (c->aff == 7) os(&o, "multi"); else oc(&o, '-');
        oc(&o, ',');
        ou(&o, c->pri); oc(&o, ',');
        ou(&o, da); oc(&o, ','); ou(&o, db); oc(&o, ',');
        fmt_opt_pct3(&o, ticks, dt64, busy_ok); oc(&o, ',');
        if (c->used == ~0ULL) { } else ou(&o, c->used);
        oc(&o, ','); ou(&o, c->size); oc(&o, ',');
        oc(&o, (name_eq(c->name, "TSK1002") || name_eq(c->name, "TSK2003") || name_eq(c->name, "TSK4004")) ? '1' : '0');
        oc(&o, ','); oc(&o, stale ? '1' : '0'); oc(&o, ',');
        os(&o, "0x"); ohex(&o, c->entry, 9); oc(&o, ',');
        os(&o, "0x"); ohex(&o, c->status, 8); oc(&o, '\n');
        writer_put(b, tw, dev, line, o.len);
        if (tw->overflow || tw->error) return -1;
    }
    return 0;
}

/* ---------- prefault (camera backend needs present private pages before DFS DMA) ---------- */
void camrec_prefault(void) {
    for (int i = 0; i < 4096; i += 4096) g_io[i] = 0;
    g_fat[0] = 0;
    for (int i = 0; i < DIRBUF_SIZE; i += 4096) g_dir[i] = 0;
}

/* ---------- main recording loop ---------- */
static void loge(Backend *b, const char *msg) { if (b->log) b->log(b->ctx, msg); }

int camrec_run(Backend *b, int duration_s, int interval_ms, int task_window_s) {
    if (interval_ms < 50) interval_ms = 50;
    if (task_window_s < 1) task_window_s = 1;
    int dev = 0;

    if (dfs_open(b, dev) != 0) { loge(b, "camrec: DFS open failed; is dfs running?\n"); return 10; }
    if (exfat_mount(b, dev) != 0) { loge(b, "camrec: exFAT mount failed (no card / not exFAT?)\n"); dfs_close(b, dev); return 11; }
    FileMap lf, tf;
    if (exfat_find(b, dev, "CAMRECL.BIN", &lf) != 0) { loge(b, "camrec: CAMRECL.BIN not found on SD (run sdprep.py first)\n"); dfs_close(b, dev); return 12; }
    if (exfat_find(b, dev, "CAMRECT.BIN", &tf) != 0) { loge(b, "camrec: CAMRECT.BIN not found on SD (run sdprep.py first)\n"); dfs_close(b, dev); return 13; }

    Writer lw, tw;
    writer_init(&lw, &lf);
    writer_init(&tw, &tf);
    writer_puts(b, &lw, dev, LIVE_HEADER);
    writer_puts(b, &tw, dev, TASK_HEADER);
    if (lw.error || tw.error) { loge(b, "camrec: initial write failed (DFS error)\n"); dfs_close(b, dev); return 14; }

    i64 tsec; long tnsec;
    b->now(b->ctx, &tsec, &tnsec);
    LinuxS Lprev, Lcur;
    RtosS Rprev, Rcur;
    TaskSnap SnapPrev, SnapCur;
    if (b->prepare) b->prepare(b->ctx);
    parse_linux(b, &Lprev, 0);
    sample_rtos(b, &Rprev);
    sample_tasks(b, &SnapPrev);
    char iso_prev[32], iso_cur[32];
    iso_time(tsec, tnsec, iso_prev);
    TaskSnap *tp = &SnapPrev, *tc = &SnapCur;

    int samples_per_window = (task_window_s * 1000 + interval_ms - 1) / interval_ms;
    if (samples_per_window < 1) samples_per_window = 1;
    int wid = 0, sample_idx = 0;
    int win_lb_sum = 0, win_lb_cnt = 0, win_mem_sum = 0, win_mem_cnt = 0;

    int max_samples = duration_s > 0 ? (duration_s * 1000) / interval_ms : 0;
    int rc = 0;
    for (;;) {
        if (max_samples && sample_idx >= max_samples) break;
        if (lw.overflow || tw.overflow) { loge(b, "camrec: SD placeholder file full; stopping\n"); break; }
        if (lw.error || tw.error) { loge(b, "camrec: DFS write error; stopping\n"); rc = 15; break; }
        /* sleep interval_ms */
        b->sleep_ms(b->ctx, interval_ms);
        if (b->prepare) b->prepare(b->ctx);
        b->now(b->ctx, &tsec, &tnsec);
        iso_time(tsec, tnsec, iso_cur);
        parse_linux(b, &Lcur, 1);
        sample_rtos(b, &Rcur);
        sample_tasks(b, tc);

        LiveRow row;
        mzero(&row, sizeof(row));
        row.sec = tsec; row.nsec = tnsec;
        scopy(row.iso, iso_cur, sizeof(row.iso));
        row.L = Lcur;
        row.R = Rcur;
        row.busy_bp = linux_busy_bp(&Lcur, &Lprev);
        row.mem_bp = linux_mem_bp(&Lcur);
        u32 dt = Rcur.clock - Rprev.clock;
        row.dt = dt;
        row.rtos_ok = (dt > 0 && dt < 0x80000000u);
        for (int i = 0; i < 3; i++) {
            row.cpu_bp[i] = -1;
            if (row.rtos_ok) {
                u64 da = lane_delta(Rcur.idle[i].a, Rprev.idle[i].a);
                u64 db = lane_delta(Rcur.idle[i].b, Rprev.idle[i].b);
                u64 idle = da + db;
                if (idle > 0 && idle <= (u64)dt) {
                    u64 busy = (u64)dt - idle;
                    row.cpu_bp[i] = (int)((busy * 10000ULL + (u64)dt / 2) / (u64)dt);
                }
            }
        }
        char line[1024];
        live_row_text(&row, &Rprev, line, sizeof(line));
        writer_put(b, &lw, dev, line, slen(line));

        /* accumulate window averages */
        if (row.busy_bp >= 0) { win_lb_sum += row.busy_bp; win_lb_cnt++; }
        if (row.mem_bp >= 0) { win_mem_sum += row.mem_bp; win_mem_cnt++; }

        sample_idx++;
        if (sample_idx % samples_per_window == 0) {
            wid++;
            int lb = win_lb_cnt ? win_lb_sum / win_lb_cnt : -1;
            int mb = win_mem_cnt ? win_mem_sum / win_mem_cnt : -1;
            task_window_write(b, &tw, dev, wid, tp, tc, iso_prev, iso_cur, lb, mb);
            /* swap snapshot pointers: previous = current */
            { TaskSnap *tmp = tp; tp = tc; tc = tmp; }
            iso_prev[0] = 0; scopy(iso_prev, iso_cur, sizeof(iso_prev));
            win_lb_sum = 0; win_lb_cnt = 0; win_mem_sum = 0; win_mem_cnt = 0;
        }

        /* current becomes previous for live stats */
        Lprev = Lcur;
        Rprev = Rcur;
    }

    /* flush partial sectors */
    if (!lw.error && lw.fill) writer_flush(b, &lw, dev);
    if (!tw.error && tw.fill) writer_flush(b, &tw, dev);

    char msg[160];
    Out o = {msg, sizeof(msg), 0};
    os(&o, "camrec: samples="); ou(&o, (u64)sample_idx);
    os(&o, " windows="); ou(&o, (u64)wid);
    os(&o, " live_bytes="); ou(&o, lw.flushed);
    os(&o, " task_bytes="); ou(&o, tw.flushed);
    if (lw.overflow || tw.overflow) os(&o, " (full)");
    os(&o, "\n");
    loge(b, msg);
    dfs_close(b, dev);
    return rc;
}
