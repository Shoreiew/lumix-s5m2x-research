/* camrec.c -- camera-side SD offline recorder (DC-S5M2X, aarch64, static).
 *
 * Usage: camrec [duration_s=300] [interval_ms=1000] [task_window_s=5]
 *   duration_s 0 = run until file full or killed.
 * Needs: /tmp/camprof SD placeholders created by Mac sdprep.py; dfs running.
 * Read-only for RTOS memory; writes only into the two placeholder files' own
 * clusters on SD via DFS. No NAND/firmware access. */
#include "camcore.h"

#define SYS_READ 63
#define SYS_WRITE 64
#define SYS_CLOSE 57
#define SYS_OPENAT 56
#define SYS_PREAD64 67
#define SYS_NANOSLEEP 101
#define SYS_CLOCK_GETTIME 113
#define SYS_SOCKET 198
#define SYS_CONNECT 203
#define SYS_MMAP 222
#define SYS_MUNMAP 215
#define AT_FDCWD -100
#define O_RDONLY 0
#define O_RDWR 2
#define O_CLOEXEC 0x80000
#define PROT_READ 1
#define PROT_WRITE 2
#define MAP_SHARED 1
#define MAP_PRIVATE 2
#define MAP_ANONYMOUS 0x20

static i64 sys6(i64 n, i64 a, i64 b, i64 c, i64 d, i64 e, i64 f) {
    register i64 x8 __asm__("x8") = n;
    register i64 x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c;
    register i64 x3 __asm__("x3") = d, x4 __asm__("x4") = e, x5 __asm__("x5") = f;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory");
    return x0;
}
static int slen(const char *s) { int n = 0; while (s[n]) n++; return n; }
static void logmsg(void *ctx, const char *s) { (void)ctx; sys6(SYS_WRITE, 1, (i64)s, slen(s), 0, 0, 0); }
static int s2i(const char *s) { int neg = 0, v = 0; if (*s == '-') { neg = 1; s++; } while (*s >= '0' && *s <= '9') { v = v * 10 + (*s - '0'); s++; } return neg ? -v : v; }

/* --- DFS socket --- */
static int g_sock = -1;
struct sockaddr_un { u16 sun_family; char sun_path[108]; };
static int dfs_connect(void) {
    i64 fd = sys6(SYS_SOCKET, 1, 1, 0, 0, 0, 0);
    if (fd < 0) return -1;
    struct sockaddr_un sa;
    for (int i = 0; i < (int)sizeof(sa); i++) ((char *)&sa)[i] = 0;
    sa.sun_family = 1;
    const char *p = "/tmp/unix_sockstream_dfslib";
    int i = 0; while (p[i] && i < 107) { sa.sun_path[i] = p[i]; i++; }
    if (sys6(SYS_CONNECT, fd, (i64)&sa, 2 + i + 1, 0, 0, 0) < 0) { sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0); return -1; }
    return (int)fd;
}
static int write_all(int fd, const u8 *buf, int n) {
    int off = 0;
    while (off < n) {
        i64 r = sys6(SYS_WRITE, fd, (i64)(buf + off), n - off, 0, 0, 0);
        if (r <= 0) return -1;
        off += (int)r;
    }
    return 0;
}
static int read_all(int fd, u8 *buf, int n) {
    int off = 0;
    while (off < n) {
        i64 r = sys6(SYS_READ, fd, (i64)(buf + off), n - off, 0, 0, 0);
        if (r <= 0) return -1;
        off += (int)r;
    }
    return 0;
}
static int be_xfer(void *ctx, const u8 *req, u8 *resp) {
    (void)ctx;
    for (int attempt = 0; attempt < 2; attempt++) {
        if (g_sock < 0) g_sock = dfs_connect();
        if (g_sock < 0) return -1;
        if (write_all(g_sock, req, 0xd0) == 0 && read_all(g_sock, resp, 0xd0) == 0) return 0;
        sys6(SYS_CLOSE, g_sock, 0, 0, 0, 0, 0);
        g_sock = -1;
    }
    return -1;
}

/* --- physical address of our user buffers via /proc/self/pagemap --- */
static int g_pm = -1;
static u64 be_pa_of(void *ctx, void *va) {
    (void)ctx;
    if (g_pm < 0) g_pm = (int)sys6(SYS_OPENAT, AT_FDCWD, (i64)"/proc/self/pagemap", O_RDONLY, 0, 0, 0);
    if (g_pm < 0) return 0;
    u64 v = (u64)va;
    u64 ent = 0;
    i64 off = (i64)((v >> 12) * 8);
    if (sys6(SYS_PREAD64, g_pm, (i64)&ent, 8, off, 0, 0) != 8) return 0;
    if (!(ent >> 63)) return 0;
    u64 pfn = ent & ((1ULL << 55) - 1);
    if (!pfn) return 0;
    return (pfn << 12) | (v & 0xfff);
}

/* --- /proc reads --- */
static int be_proc_read(void *ctx, const char *path, char *out, int cap) {
    (void)ctx;
    i64 fd = sys6(SYS_OPENAT, AT_FDCWD, (i64)path, O_RDONLY, 0, 0, 0);
    if (fd < 0) return -1;
    int off = 0;
    while (off < cap) {
        i64 r = sys6(SYS_READ, fd, (i64)(out + off), cap - off, 0, 0, 0);
        if (r <= 0) break;
        off += (int)r;
    }
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
    return off;
}

static void be_now(void *ctx, i64 *sec, long *nsec) {
    (void)ctx;
    struct { i64 s; i64 ns; } ts = {0, 0};
    sys6(SYS_CLOCK_GETTIME, 0, (i64)&ts, 0, 0, 0, 0);
    *sec = ts.s; *nsec = (long)ts.ns;
}
static void be_sleep(void *ctx, int ms) {
    (void)ctx;
    struct { i64 s; i64 ns; } ts;
    ts.s = ms / 1000;
    ts.ns = (i64)(ms % 1000) * 1000000LL;
    sys6(SYS_NANOSLEEP, (i64)&ts, 0, 0, 0, 0, 0);
}

int main(i64 argc, char **argv) {
    int duration = argc > 1 ? s2i(argv[1]) : 300;
    int interval = argc > 2 ? s2i(argv[2]) : 1000;
    int taskwin = argc > 3 ? s2i(argv[3]) : 5;
    if (interval < 50) interval = 50;
    if (taskwin < 1) taskwin = 1;

    i64 ex = sys6(SYS_OPENAT, AT_FDCWD, (i64)"/dev/exmem", O_RDONLY, 0, 0, 0);
    if (ex < 0) { logmsg(0, "camrec: open /dev/exmem failed\n"); return 2; }
    void *cm = (void *)sys6(SYS_MMAP, 0, 0x1000, PROT_READ, MAP_SHARED, ex, 0x417D29000);
    if ((u64)cm >= (u64)-4095) { logmsg(0, "camrec: mmap clock failed\n"); return 3; }
    void *pm = (void *)sys6(SYS_MMAP, 0, 43 * 4096, PROT_READ, MAP_SHARED, ex, 0x417D7D000);
    if ((u64)pm >= (u64)-4095) { logmsg(0, "camrec: mmap pool failed\n"); return 3; }
    volatile u8 *clock = (volatile u8 *)cm + 0x580;
    volatile u8 *pool = (volatile u8 *)pm;
    /* sanity: clock > 0 and pool slot 128 is TSK1002 */
    u32 clk = *(volatile u32 *)clock;
    u32 tid0 = *(volatile u32 *)(pool + 0xAAB0 + 0x10);
    char nm[9]; for (int i = 0; i < 8; i++) nm[i] = (char)pool[0xAAB0 + 0x140 + i]; nm[8] = 0;
    if (!clk || tid0 != 0x01000083 || nm[0] != 'T' || nm[1] != 'S' || nm[2] != 'K' || nm[3] != '1' || nm[4] != '0' || nm[5] != '0' || nm[6] != '2') {
        logmsg(0, "camrec: RTOS mapping check failed (not V2.7 or screen asleep?) tid=");
        char b[16]; int k = 0; u32 t = tid0; char h[] = "0123456789abcdef";
        for (int i = 7; i >= 0; i--) b[k++] = h[(t >> (4 * i)) & 15];
        b[k++] = '\n'; sys6(SYS_WRITE, 1, (i64)b, k, 0, 0, 0);
        return 4;
    }
    camrec_prefault();
    Backend b;
    for (unsigned long i = 0; i < sizeof(b); i++) ((u8 *)&b)[i] = 0;
    b.xfer = be_xfer;
    b.pa_of = be_pa_of;
    b.proc_read = be_proc_read;
    b.now = be_now;
    b.sleep_ms = be_sleep;
    b.clock = clock;
    b.pool = pool;
    b.log = logmsg;
    int rc = camrec_run(&b, duration, interval, taskwin);
    if (g_sock >= 0) sys6(SYS_CLOSE, g_sock, 0, 0, 0, 0, 0);
    if (g_pm >= 0) sys6(SYS_CLOSE, g_pm, 0, 0, 0, 0, 0);
    sys6(SYS_MUNMAP, (i64)cm, 0x1000, 0, 0, 0, 0);
    sys6(SYS_MUNMAP, (i64)pm, 43 * 4096, 0, 0, 0, 0);
    sys6(SYS_CLOSE, ex, 0, 0, 0, 0, 0);
    return rc;
}
