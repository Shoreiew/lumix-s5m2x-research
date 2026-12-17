/* Minimal read-only memory probe/dumper for the camera console (aarch64, static).
 * No libc; direct syscalls. Never opens devices for write unless flags request it.
 *
 * Usage:
 *   readmem probe <dev> <flags_hex> <pa_hex> <iters> [flush]
 *   readmem dump  <dev> <flags_hex> <pa_hex> <len>   (raw bytes -> stdout)
 *   readmem hex   <dev> <flags_hex> <pa_hex> <len>   (hex -> stdout)
 */
typedef unsigned long u64;
typedef long i64;
typedef unsigned int u32;

static i64 sys6(i64 n, i64 a, i64 b, i64 c, i64 d, i64 e, i64 f) {
    register i64 x8 __asm__("x8") = n;
    register i64 x0 __asm__("x0") = a;
    register i64 x1 __asm__("x1") = b;
    register i64 x2 __asm__("x2") = c;
    register i64 x3 __asm__("x3") = d;
    register i64 x4 __asm__("x4") = e;
    register i64 x5 __asm__("x5") = f;
    __asm__ volatile("svc #0" : "+r"(x0)
                     : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5)
                     : "memory");
    return x0;
}

#define PROT_READ 1
#define MAP_SHARED 1
#define O_RDONLY 0
#define O_WRONLY 1
#define O_CREAT 64
#define O_TRUNC 512
#define O_CLOEXEC 0x80000
#define AT_FDCWD -100
#define SYS_IOCTL 29
#define SYS_OPENAT 56
#define SYS_CLOSE 57
#define SYS_WRITE 64
#define SYS_READ 63
#define SYS_NANOSLEEP 101
#define SYS_MMAP 222

struct ts { i64 sec; i64 ns; };
struct exmem_cache { void *addr; u64 size; };

static void outs(const char *s) {
    i64 n = 0;
    while (s[n]) n++;
    sys6(SYS_WRITE, 1, (i64)s, n, 0, 0, 0);
}
static void out_hex(u64 v) {
    char b[17];
    const char *h = "0123456789abcdef";
    for (int i = 15; i >= 0; i--) { b[i] = h[v & 15]; v >>= 4; }
    b[16] = '\n';
    sys6(SYS_WRITE, 1, (i64)b, 17, 0, 0, 0);
}
static void out_num(i64 v) {
    char buf[24];
    int i = 0;
    if (v < 0) { outs("-"); v = -v; }
    if (v == 0) buf[i++] = '0';
    while (v > 0) { buf[i++] = (char)('0' + (v % 10)); v /= 10; }
    char out[24];
    int j = 0;
    while (i > 0) out[j++] = buf[--i];
    out[j++] = '\n';
    sys6(SYS_WRITE, 1, (i64)out, j, 0, 0, 0);
}
static int streq(const char *a, const char *b) {
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}
static u64 pnum(const char *s) {
    int base = 10;
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) { base = 16; s += 2; }
    u64 v = 0;
    for (; *s; s++) {
        char c = *s;
        int d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (base == 16 && c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else if (base == 16 && c >= 'A' && c <= 'F') d = c - 'A' + 10;
        else break;
        v = v * (u64)base + (u64)d;
    }
    return v;
}
static void sleep_ms(i64 ms) {
    struct ts t;
    t.sec = ms / 1000;
    t.ns = (ms % 1000) * 1000000;
    sys6(SYS_NANOSLEEP, (i64)&t, 0, 0, 0, 0, 0);
}
static i64 open_dev(const char *p, i64 flags) {
    return sys6(SYS_OPENAT, AT_FDCWD, (i64)p, flags | O_CLOEXEC, 0, 0, 0);
}
static char *map_dev(i64 fd, u64 pa, u64 len) {
    u64 start = pa & ~0xfffUL;
    u64 end = (pa + len + 0xfffUL) & ~0xfffUL;
    i64 r = sys6(SYS_MMAP, 0, (i64)(end - start), PROT_READ, MAP_SHARED, fd, (i64)start);
    if ((u64)r >= (u64)-4095) return 0;
    return (char *)r;
}


static u32 rd32(const unsigned char *p) {
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}
static u64 rd64(const unsigned char *p) {
    return (u64)rd32(p) | ((u64)rd32(p + 4) << 32);
}
static void out_dec(u64 v) {
    char b[24];
    int n = 0;
    if (v == 0) b[n++] = '0';
    while (v > 0) { b[n++] = (char)('0' + (v % 10)); v /= 10; }
    for (int i = n - 1; i >= 0; i--) sys6(SYS_WRITE, 1, (i64)&b[i], 1, 0, 0, 0);
}

/* mem: read-only SMU ledger summary + RTOS task-stack usage + per-core
 * top-3 tasks since the previous `readmem mem` call (state in /tmp only).
 * SMU_FLAG @ 0x4172A6C20 (4000B), SMU_USED @ 0x411E4C020 (648000B),
 * TCB pool @ 0x417D7D000 (43 pages, slots start +0x2B0, stride 0x150),
 * RTOS clock @ 0x417D29580. */
static unsigned char prev_pool[43 * 4096];
struct topent { char name[9]; u32 val10; };
static int state_read(u64 *mid_out) {
    i64 fd = sys6(SYS_OPENAT, AT_FDCWD, (i64)"/tmp/.camtop_tcbprev.bin", O_RDONLY, 0, 0, 0);
    if (fd < 0) return 0;
    u64 mid = 0;
    i64 n = sys6(SYS_READ, fd, (i64)&mid, 8, 0, 0, 0);
    i64 m = 0;
    if (n == 8) m = sys6(SYS_READ, fd, (i64)prev_pool, sizeof(prev_pool), 0, 0, 0);
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
    if (n != 8 || m != (i64)sizeof(prev_pool)) return 0;
    *mid_out = mid;
    return 1;
}
static void state_write(u64 mid, const unsigned char *pool) {
    i64 fd = sys6(SYS_OPENAT, AT_FDCWD, (i64)"/tmp/.camtop_tcbprev.bin", O_WRONLY | O_CREAT | O_TRUNC, 0644, 0, 0);
    if (fd < 0) return;
    sys6(SYS_WRITE, fd, (i64)&mid, 8, 0, 0, 0);
    sys6(SYS_WRITE, fd, (i64)pool, sizeof(prev_pool), 0, 0, 0);
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
}
static u64 lane32(u32 n, u32 o) { return n >= o ? (u64)(n - o) : (u64)n + (1UL << 32) - (u64)o; }
static void out_busy(u32 v10) { out_dec(v10 / 10); outs("."); out_dec(v10 % 10); }

static int do_mem(void) {
    i64 fd = open_dev("/dev/exmem", 0);
    if (fd < 0) { outs("MEM ERR open\n"); return 3; }
    u64 flagpa = 0x4172A6C20UL, usedpa = 0x411E4C020UL, tcbpa = 0x417D7D000UL, clockpa = 0x417D29580UL;
    unsigned char *fm = (unsigned char *)map_dev(fd, flagpa, 4000);
    unsigned char *um = (unsigned char *)map_dev(fd, usedpa, 648000);
    unsigned char *tm = (unsigned char *)map_dev(fd, tcbpa, 43 * 4096);
    unsigned char *cm = (unsigned char *)map_dev(fd, clockpa, 8);
    if (!fm || !um || !tm || !cm) { outs("MEM ERR mmap\n"); return 4; }
    unsigned char *f = fm + (flagpa & 0xfffUL);
    unsigned char *u = um + (usedpa & 0xfffUL);
    unsigned char *t = tm + (tcbpa & 0xfffUL);
    unsigned char *cp = cm + (clockpa & 0xfffUL);
    u64 c0 = rd64(cp);
    u64 used = 0, ns = 0, sec = 0;
    u64 active = 0;
    for (u64 i = 0; i < 1000; i++) {
        if (rd32(f + i * 4) == 0) continue;
        unsigned char *e = u + i * 0x288;
        u64 pa = rd64(e + 0x08);
        u64 size = rd64(e + 0x10);
        if (size == 0 || size > (16UL << 30)) continue;
        active++;
        used += size;
        if (pa >= 0x400000000UL && pa < 0x480000000UL) ns += size; else sec += size;
    }
    u64 stk = 0, stk_res = 0;
    for (u64 i = 0; i < 508; i++) {
        unsigned char *p = t + 0x2B0 + i * 0x150;
        u32 tid = rd32(p + 0x10);
        if ((tid >> 24) != 1 || (tid & 0xffff) != (u32)(i + 3)) continue;
        u64 size = rd32(p + 0x38);
        u64 top = rd64(p + 0x118);
        u64 sp = rd64(p + 0x120);
        u64 su = top > sp ? top - sp : 0;
        stk += su;
        stk_res += size;
    }
    u64 c1 = rd64(cp);
    u64 mid = c0 + (c1 >= c0 ? (c1 - c0) / 2 : 0);
    struct topent top[3][3];
    int ntop[3] = {0, 0, 0};
    u64 prev_mid = 0;
    int have_prev = state_read(&prev_mid);
    if (have_prev) {
        u64 dt = mid >= prev_mid ? mid - prev_mid : 0;
        if (dt >= 20 && dt <= 5000) {
            for (u64 i = 0; i < 508; i++) {
                unsigned char *p = t + 0x2B0 + i * 0x150;
                unsigned char *q = prev_pool + 0x2B0 + i * 0x150;
                u32 tid = rd32(p + 0x10), ptid = rd32(q + 0x10);
                if (tid != ptid) continue;
                if ((tid >> 24) != 1 || (tid & 0xffff) != (u32)(i + 3)) continue;
                int same = 1;
                for (int j = 0; j < 8; j++) if (p[0x140 + j] != q[0x140 + j]) { same = 0; break; }
                if (!same) continue;
                char nm[9];
                int k = 0;
                for (; k < 8; k++) {
                    unsigned char ch = p[0x140 + k];
                    if (ch == 0) break;
                    nm[k] = (char)ch;
                }
                nm[k] = 0;
                if (k == 0) continue;
                if (streq(nm, "TSK1002") || streq(nm, "TSK2003") || streq(nm, "TSK4004")) continue;
                u32 aff = rd32(p + 0x148);
                int core = aff == 1 ? 0 : aff == 2 ? 1 : aff == 4 ? 2 : -1;
                if (core < 0) continue;
                u64 ticks = lane32(rd32(p + 0x108), rd32(q + 0x108)) + lane32(rd32(p + 0x10c), rd32(q + 0x10c));
                if (ticks == 0) continue;
                u32 v10 = (u32)((1000UL * ticks + dt / 2) / dt);
                if (v10 == 0) continue;
                int pos = ntop[core];
                if (pos < 3) { ntop[core] = pos + 1; }
                else if (v10 <= top[core][2].val10) continue;
                else pos = 2;
                while (pos > 0 && top[core][pos - 1].val10 < v10) {
                    top[core][pos] = top[core][pos - 1];
                    pos--;
                }
                for (int j = 0; j < 9; j++) top[core][pos].name[j] = nm[j];
                top[core][pos].val10 = v10;
            }
        }
    }
    state_write(mid, t);
    outs("MEM smu_used="); out_dec(used);
    outs(" smu_active="); out_dec(active);
    outs(" smu_ns="); out_dec(ns);
    outs(" smu_sec="); out_dec(sec);
    outs(" stk_used="); out_dec(stk);
    outs(" stk_res="); out_dec(stk_res);
    outs("\n");
    for (int c = 0; c < 3; c++) {
        if (ntop[c] == 0) continue;
        outs("TOP"); out_dec((u64)c);
        for (int j = 0; j < ntop[c]; j++) {
            outs(" "); outs(top[c][j].name); outs("="); out_busy(top[c][j].val10);
        }
        outs("\n");
    }
    return 0;
}

int main(i64 argc, char **argv) {
    if (argc >= 2 && streq(argv[1], "mem")) {
        return do_mem();
    }
    if (argc < 5) {
        outs("usage: readmem probe|dump|hex <dev> <flags> <pa> [len/iters] [flush]\n");
        return 2;
    }
    const char *mode = argv[1];
    const char *dev = argv[2];
    i64 flags = (i64)pnum(argv[3]);
    u64 pa = pnum(argv[4]);

    if (streq(mode, "probe")) {
        i64 iters = argc > 5 ? (i64)pnum(argv[5]) : 10;
        int flush = argc > 6 ? 1 : 0;
        i64 fd = open_dev(dev, flags);
        if (fd < 0) { outs("open_err "); out_num(-fd); return 3; }
        char *m = map_dev(fd, pa, 8);
        if (!m) { outs("mmap_err\n"); return 4; }
        u64 off = pa & 0xfffUL;
        for (i64 i = 0; i < iters; i++) {
            if (flush) {
                struct exmem_cache op;
                op.addr = (void *)(m + off);
                op.size = 8;
                i64 r = sys6(SYS_IOCTL, fd, 0x7003, (i64)&op, 0, 0, 0);
                if (i == 0) { outs("ioctl="); out_num(r); }
            }
            u64 v = *(volatile u64 *)(m + off);
            out_hex(v);
            if (i + 1 < iters) sleep_ms(250);
        }
        return 0;
    }
    if (argc < 6) { outs("missing len\n"); return 2; }
    u64 len = pnum(argv[5]);
    i64 fd = open_dev(dev, flags);
    if (fd < 0) { outs("open_err "); out_num(-fd); return 3; }
    char *m = map_dev(fd, pa, len);
    if (!m) { outs("mmap_err\n"); return 4; }
    u64 off = pa & 0xfffUL;
    if (streq(mode, "dump")) {
        u64 done = 0;
        while (done < len) {
            i64 n = sys6(SYS_WRITE, 1, (i64)(m + off + done), (i64)(len - done), 0, 0, 0);
            if (n <= 0) break;
            done += (u64)n;
        }
        return 0;
    }
    if (streq(mode, "hex")) {
        static const char hx[] = "0123456789abcdef";
        char line[131];
        u64 i = 0;
        while (i < len) {
            u64 chunk = len - i;
            if (chunk > 64) chunk = 64;
            for (u64 j = 0; j < chunk; j++) {
                unsigned char b = (unsigned char)m[off + i + j];
                line[j * 2] = hx[b >> 4];
                line[j * 2 + 1] = hx[b & 15];
            }
            line[chunk * 2] = '\n';
            sys6(SYS_WRITE, 1, (i64)line, (i64)(chunk * 2 + 1), 0, 0, 0);
            i += chunk;
        }
        return 0;
    }
    outs("unknown mode\n");
    return 2;
}
