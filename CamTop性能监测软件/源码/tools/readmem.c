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
typedef unsigned short u16;
typedef unsigned char u8;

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
#define SYS_CLOCK_GETTIME 113
#define SYS_MMAP 222

struct ts { i64 sec; i64 ns; };
struct exmem_cache { void *addr; u64 size; };

static void outs(const char *s) {
    i64 n = 0;
    while (s[n]) n++;
    sys6(SYS_WRITE, 1, (i64)s, n, 0, 0, 0);
}
static void out_hex_inline(u64 v) {
    char b[16];
    const char *h = "0123456789abcdef";
    for (int i = 15; i >= 0; i--) { b[i] = h[v & 15]; v >>= 4; }
    sys6(SYS_WRITE, 1, (i64)b, 16, 0, 0, 0);
}
static void out_hex_compact(u64 v) {
    if (v == 0) { outs("0"); return; }
    char b[16];
    const char *h = "0123456789abcdef";
    int n = 0;
    while (v > 0) { b[n++] = h[v & 15]; v >>= 4; }
    for (int i = n - 1; i >= 0; i--) sys6(SYS_WRITE, 1, (i64)&b[i], 1, 0, 0, 0);
}
static void out_hex(u64 v) {
    out_hex_inline(v);
    outs("\n");
}
static void out_le64_hex(u64 v) {
    char b[17];
    const char *h = "0123456789abcdef";
    for (int i = 0; i < 8; i++) {
        unsigned char byte = (unsigned char)((v >> (i * 8)) & 0xff);
        b[i * 2] = h[byte >> 4];
        b[i * 2 + 1] = h[byte & 15];
    }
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
static u64 mono_ms(void) {
    struct ts t;
    t.sec = 0; t.ns = 0;
    if (sys6(SYS_CLOCK_GETTIME, 1 /* CLOCK_MONOTONIC */, (i64)&t, 0, 0, 0, 0) < 0) return 0;
    return (u64)t.sec * 1000UL + (u64)t.ns / 1000000UL;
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

static int starts_with(const char *s, const char *p) {
    while (*p) { if (*s++ != *p++) return 0; }
    return 1;
}

/* Task-level accelerator proxies, computed from the same TCB counters as TOP.
 * These are RTOS task busy sums (one core = 100%), NOT hardware engine
 * utilization. Fixed order matches ACC output keys:
 *   gpu=GPUSx + GPUUx (5), npu=IAOPTSK + SCOJTSK (2, AI/scene worker proxy),
 *   af=IAFPTSK + ISPFAMxx/ISPFASxx (5, AF-only workers; NOT NPU),
 *   isp=image pipeline task group (76), pb3=postboot3 entry range (74, mixed
 *   VCL/playback/camera; NOT all encoder), pb1=postboot1 entry range (7,
 *   graphics/display; NOT all confirmed), pb5=postboot5 entry range (11),
 *   sensor=SEN_* + SRO* (12), audio=AUD_* (2).
 * Entry ranges: 236-b / 508-task map. Names win over ranges (GPU/ISP/workers
 * are classified before the module ranges). */
static int accel_cat(const char *nm, u64 entry) {
    if (starts_with(nm, "GPU")) return 0;
    if (streq(nm, "IAOPTSK") || streq(nm, "SCOJTSK")) return 1;
    if (streq(nm, "IAFPTSK") || starts_with(nm, "ISPFAM") || starts_with(nm, "ISPFAS")) return 2;
    if (starts_with(nm, "B2B") || starts_with(nm, "B2R") || starts_with(nm, "R2Y")
        || starts_with(nm, "CNOFL") || starts_with(nm, "CNOTF") || starts_with(nm, "IPU")
        || starts_with(nm, "RSZ") || starts_with(nm, "HDR") || starts_with(nm, "LTM")
        || starts_with(nm, "TDNR") || starts_with(nm, "IMTOP") || starts_with(nm, "ISP")) return 3;
    if (entry >= 0x11F416000UL && entry < 0x11FBF6000UL) return 4;
    if (entry >= 0x11EDB6000UL && entry < 0x11F3F6000UL) return 5;
    if (entry >= 0x11FC16000UL && entry < 0x11FE00000UL) return 6;
    if (starts_with(nm, "SEN_") || starts_with(nm, "SRO")) return 7;
    if (starts_with(nm, "AUD_")) return 8;
    return -1;
}

static int do_mem_fd(i64 fd) {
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
    u64 acc[9] = {0, 0, 0, 0, 0, 0, 0, 0, 0};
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
                u64 ticks = lane32(rd32(p + 0x108), rd32(q + 0x108)) + lane32(rd32(p + 0x10c), rd32(q + 0x10c));
                if (ticks == 0) continue;
                u32 v10 = (u32)((1000UL * ticks + dt / 2) / dt);
                if (v10 == 0) continue;
                int ac = accel_cat(nm, rd64(p + 0x28));
                if (ac >= 0) acc[ac] += v10;
                u32 aff = rd32(p + 0x148);
                int core = aff == 1 ? 0 : aff == 2 ? 1 : aff == 4 ? 2 : -1;
                if (core < 0) continue;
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
    static const char *akeys[9] = {"gpu", "npu", "af", "isp", "pb3", "pb1", "pb5", "sensor", "audio"};
    outs("ACC");
    for (int i = 0; i < 9; i++) {
        outs(" "); outs(akeys[i]); outs("="); out_busy((u32)acc[i]);
    }
    outs("\n");
    return 0;
}

static int do_mem(void) {
    i64 fd = open_dev("/dev/exmem", 0);
    if (fd < 0) { outs("MEM ERR open\n"); return 3; }
    int rc = do_mem_fd(fd);
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
    return rc;
}

/* tick: single-process combined Linux /proc + RTOS clock/idle snapshot
 * (replaces 9-10 separate fork+exec calls per sample). Reads clock_before,
 * 3 idle counters, and clock_after back-to-back in microseconds.
 * Optional `with_mem=1` appends `MEM\n` + `do_mem_fd(fd)` using the same fd. */
static void cat_proc(const char *path, int first_line_only) {
    i64 fd = open_dev(path, O_RDONLY);
    if (fd < 0) return;
    static char buf[4096];
    for (;;) {
        i64 n = sys6(SYS_READ, fd, (i64)buf, sizeof(buf), 0, 0, 0);
        if (n <= 0) break;
        if (first_line_only) {
            i64 cut = n;
            for (i64 i = 0; i < n; i++) {
                if (buf[i] == '\n') { cut = i + 1; break; }
            }
            sys6(SYS_WRITE, 1, (i64)buf, cut, 0, 0, 0);
            if (cut < n || buf[cut - 1] == '\n') break;
        } else {
            sys6(SYS_WRITE, 1, (i64)buf, n, 0, 0, 0);
        }
    }
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
}

static int do_tick(int with_mem) {
    cat_proc("/proc/stat", 1);
    cat_proc("/proc/meminfo", 0);
    cat_proc("/proc/loadavg", 0);
    cat_proc("/proc/uptime", 0);
    outs("CTK\n");
    i64 fd = open_dev("/dev/exmem", 0);
    if (fd < 0) return 3;
    u64 clockpa = 0x417D29580UL;
    u64 idle_base = 0x417D87BB8UL; /* TSK1002 (0x417D87AB0) + 0x108; stride 0x150 for CPU0/1/2 */
    unsigned char *cm = (unsigned char *)map_dev(fd, clockpa, 8);
    unsigned char *im = (unsigned char *)map_dev(fd, idle_base, 0x300);
    if (!cm || !im) {
        sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
        return 4;
    }
    unsigned char *cp = cm + (clockpa & 0xfffUL);
    unsigned char *ip = im + (idle_base & 0xfffUL);
    u64 c0 = rd64(cp);
    u64 i0 = rd64(ip);
    u64 i1 = rd64(ip + 0x150);
    u64 i2 = rd64(ip + 0x2A0);
    u64 c1 = rd64(cp);
    out_le64_hex(c0);
    out_le64_hex(i0);
    out_le64_hex(i1);
    out_le64_hex(i2);
    out_le64_hex(c1);
    int rc = 0;
    if (with_mem) {
        outs("MEM\n");
        rc = do_mem_fd(fd);
    }
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
    return rc;
}

/* hw: optional, read-only MMIO status / duty-cycle probe.
 * Single snapshot when dur_ms == 0; high-frequency polling (up to 500 Hz)
 * when dur_ms > 0 to measure real GPU2D / CNN(NPU) / XM6(DSP) busy duty%.
 * Sources (GPL/443):
 *   GPU2D  0x16E00000 + 0x004 HI_IDLE_STATE (bits 0..11; 0x0FFF = all idle),
 *          +0x018 CHIP_IDENTITY, +0x020 CHIP_MODEL (expect 0x355).
 *   CNN    0x1D0000C4 CNN_CTRL1: bit0 CSYSACK, bit4 CACTIVE (1 = active).
 *   XM6    0x1D000054 PSUMON0: CORIDLE0 b3, CORIDLE1 b19 (CORIDLE=1 idle).
 * Tries /dev/mem first, then /dev/exmem. Never writes a device register. */
static int do_hw(i64 dur_ms, i64 hz) {
    i64 mfd = open_dev("/dev/mem", 0);
    i64 efd = open_dev("/dev/exmem", 0);
    unsigned char *gm = 0, *dm = 0;
    const char *gdev = "none", *ddev = "none";
    if (mfd >= 0) {
        gm = (unsigned char *)map_dev(mfd, 0x16E00000UL, 0x1000);
        dm = (unsigned char *)map_dev(mfd, 0x1D000000UL, 0x100);
        if (gm) gdev = "mem";
        if (dm) ddev = "mem";
    }
    if (!gm && efd >= 0) {
        gm = (unsigned char *)map_dev(efd, 0x16E00000UL, 0x1000);
        if (gm) gdev = "exmem";
    }
    if (!dm && efd >= 0) {
        dm = (unsigned char *)map_dev(efd, 0x1D000000UL, 0x100);
        if (dm) ddev = "exmem";
    }
    if (!gm && !dm) {
        outs("HW ERR mmap\n");
        if (mfd >= 0) sys6(SYS_CLOSE, mfd, 0, 0, 0, 0, 0);
        if (efd >= 0) sys6(SYS_CLOSE, efd, 0, 0, 0, 0, 0);
        return 4;
    }
    u32 idle = 0, chip = 0, model = 0, psumon = 0, ctrl1 = 0;
    u64 nsamples = 1, elapsed = 0;
    u64 gpu_busy = 0, npu_busy = 0, dsp0_busy = 0, dsp1_busy = 0, dsp_any_busy = 0;
    if (dur_ms > 0) {
        if (dur_ms < 200) dur_ms = 200;
        if (dur_ms > 15000) dur_ms = 15000;
        if (hz < 10) hz = 10;
        if (hz > 500) hz = 500;
        i64 step = 1000 / hz;
        if (step < 2) step = 2;
        nsamples = (u64)(dur_ms / step);
        if (nsamples < 1) nsamples = 1;
        u64 t0 = mono_ms();
        for (u64 s = 0; s < nsamples; s++) {
            if (gm) {
                idle = *(volatile u32 *)(gm + 0x004);
                if ((idle & 0x0FFFU) != 0x0FFFU) gpu_busy++;
            }
            if (dm) {
                psumon = *(volatile u32 *)(dm + 0x054);
                ctrl1 = *(volatile u32 *)(dm + 0x0C4);
                if ((ctrl1 >> 4) & 1U) npu_busy++;
                int c0 = (((psumon >> 3) & 1U) == 0);
                int c1 = (((psumon >> 19) & 1U) == 0);
                if (c0) dsp0_busy++;
                if (c1) dsp1_busy++;
                if (c0 || c1) dsp_any_busy++;
            }
            if (s + 1 < nsamples) {
                u64 target = t0 + (s + 1) * (u64)step;
                u64 now = mono_ms();
                if (target > now) sleep_ms((i64)(target - now));
            }
        }
        elapsed = mono_ms() >= t0 ? mono_ms() - t0 : (u64)dur_ms;
        if (gm) { chip = rd32(gm + 0x018); model = rd32(gm + 0x020); }
    } else {
        if (gm) { idle = rd32(gm + 0x004); chip = rd32(gm + 0x018); model = rd32(gm + 0x020); }
        if (dm) { psumon = rd32(dm + 0x054); ctrl1 = rd32(dm + 0x0C4); }
    }
    outs("HW");
    outs(" gpu_ok="); out_dec(gm ? 1 : 0);
    if (gm) {
        outs(" gpu_dev="); outs(gdev);
        outs(" gpu_idle="); out_dec(idle);
        outs(" gpu_chip="); out_dec(chip);
        outs(" gpu_model="); out_dec(model);
    }
    outs(" npu_ok="); out_dec(dm ? 1 : 0);
    if (dm) {
        outs(" dsp_dev="); outs(ddev);
        outs(" psumon="); out_dec(psumon);
        outs(" cnn_ctrl1="); out_dec(ctrl1);
    }
    if (dur_ms > 0) {
        outs(" samples="); out_dec(nsamples);
        outs(" ms="); out_dec(elapsed);
        if (gm) {
            outs(" gpu_busy_pct=");
            out_busy((u32)((1000UL * gpu_busy + nsamples / 2) / nsamples));
        }
        if (dm) {
            outs(" npu_busy_pct=");
            out_busy((u32)((1000UL * npu_busy + nsamples / 2) / nsamples));
            outs(" dsp0_busy_pct=");
            out_busy((u32)((1000UL * dsp0_busy + nsamples / 2) / nsamples));
            outs(" dsp1_busy_pct=");
            out_busy((u32)((1000UL * dsp1_busy + nsamples / 2) / nsamples));
            outs(" dsp_busy_pct=");
            out_busy((u32)((1000UL * dsp_any_busy + nsamples / 2) / nsamples));
        }
    }
    outs("\n");
    if (mfd >= 0) sys6(SYS_CLOSE, mfd, 0, 0, 0, 0, 0);
    if (efd >= 0) sys6(SYS_CLOSE, efd, 0, 0, 0, 0, 0);
    return 0;
}

/* states: read-only task-state + wait-object sampling using verified TCB +0x43
 * state byte, +0x18 wait object VA, and active/current array B (0x4_17D295A0).
 * Classification (offline + live verified 2026-12-20):
 *   RUN   = task equals an active/current pointer in B[0..2];
 *   RDY   = state(+0x43) == 1 and not in B (genuine CPU-ready queue, state1 - B);
 *   WAIT  = state(+0x43) == 2 (event / mailbox / semaphore / IO wait);
 *   OTHER = state(+0x43) in {0, 4, 6, 8} (dormant=8, free=0, suspended=4/6).
 * Wake counts transitions from WAIT/OTHER into RDY/RUN.
 * wobj reports the last observed non-zero wait object VA (+0x18) while in WAIT. */
#define ST_TCB_BASE 0x117D7D2B0UL

static int do_states(i64 dur_ms, i64 hz) {
    if (dur_ms < 500) dur_ms = 3000;
    if (hz < 1 || hz > 100) hz = 20;
    i64 step = 1000 / hz;
    if (step < 5) step = 5;
    int nsamples = (int)(dur_ms / step);
    if (nsamples < 1) nsamples = 1;
    i64 fd = open_dev("/dev/exmem", 0);
    if (fd < 0) { outs("STATE ERR open\n"); return 3; }
    u64 tcbpa = 0x417D7D000UL, curpa = 0x417D295A0UL;
    unsigned char *tm = (unsigned char *)map_dev(fd, tcbpa, 43 * 4096);
    unsigned char *cm = (unsigned char *)map_dev(fd, curpa, 24);
    if (!tm || !cm) { outs("STATE ERR mmap\n"); sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0); return 4; }
    unsigned char *t = tm + 0x2B0;
    unsigned char *cp = cm + (curpa & 0xfffUL);
    static u32 cnt[508][4];
    static u16 wake[508];
    static u8 prev[508];
    static u64 wobj[508];
    for (int i = 0; i < 508; i++) {
        cnt[i][0] = cnt[i][1] = cnt[i][2] = cnt[i][3] = 0;
        wake[i] = 0; prev[i] = 255; wobj[i] = 0;
    }
    u64 t0 = mono_ms();
    for (int s = 0; s < nsamples; s++) {
        u64 cur[3] = {rd64(cp), rd64(cp + 8), rd64(cp + 16)};
        for (int i = 0; i < 508; i++) {
            unsigned char *p = t + i * 0x150;
            u32 tid = rd32(p + 0x10);
            if ((tid >> 24) != 1 || (tid & 0xffff) != (u32)(i + 3)) continue;
            u64 va = ST_TCB_BASE + (u64)i * 0x150UL;
            unsigned char st43 = p[0x43];
            int st;
            if (va == cur[0] || va == cur[1] || va == cur[2]) st = 0;
            else if (st43 == 1) st = 1;
            else if (st43 == 2) {
                st = 2;
                u64 wo = rd64(p + 0x18);
                if (wo != 0) wobj[i] = wo;
            } else st = 3;
            cnt[i][st]++;
            if (prev[i] < 4 && (prev[i] == 2 || prev[i] == 3) && (st == 0 || st == 1)) wake[i]++;
            prev[i] = (u8)st;
        }
        if (s + 1 < nsamples) {
            u64 target = t0 + (u64)(s + 1) * (u64)step;
            u64 now = mono_ms();
            if (target > now) sleep_ms((i64)(target - now));
        }
    }
    u64 elapsed = mono_ms() >= t0 ? mono_ms() - t0 : (u64)(nsamples * step);
    u64 sums[4] = {0, 0, 0, 0};
    for (int i = 0; i < 508; i++) for (int k = 0; k < 4; k++) sums[k] += cnt[i][k];
    outs("STATE samples="); out_dec((u64)nsamples); outs(" ms="); out_dec(elapsed);
    outs(" hz="); out_dec((u64)hz); outs(" mode=state43");
    static const char *sk[4] = {"run", "rdy", "wait", "other"};
    for (int k = 0; k < 4; k++) {
        outs(" avg_"); outs(sk[k]); outs("=");
        out_busy((u32)((10UL * sums[k] + nsamples / 2) / (u64)nsamples));
    }
    outs("\n");
    for (int i = 0; i < 508; i++) {
        unsigned char *p = t + i * 0x150;
        u32 tid = rd32(p + 0x10);
        if ((tid >> 24) != 1 || (tid & 0xffff) != (u32)(i + 3)) continue;
        char nm[9]; int k = 0;
        for (; k < 8; k++) { unsigned char ch = p[0x140 + k]; if (ch == 0) break; nm[k] = (char)ch; }
        nm[k] = 0;
        if (k == 0) continue;
        outs("ST "); outs(nm);
        for (int q = 0; q < 4; q++) {
            outs(" "); outs(sk[q]); outs("=");
            out_busy((u32)((1000UL * cnt[i][q] + nsamples / 2) / (u64)nsamples));
        }
        outs(" wake="); out_dec((u64)wake[i]);
        outs(" wobj="); out_hex_compact(wobj[i]);
        outs("\n");
    }
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
    return 0;
}

/* trace: high-rate (10-500 Hz) read-only run-slot trace. Samples the three
 * active/current pointers in B (0x4_17D295A0) and emits one TR line per
 * core/task change: "TR <rel_ms> <core> <name>". Uses the full 600-slot TCB
 * pool starting at 0x117D7D010 (matching do_rdy) so system/pre-slot tasks are
 * resolved instead of '?'; unresolved pointers print "?<hex>". */
#define TR_TCB_PA   0x417D7D010UL
#define TR_TCB_BASE 0x117D7D010UL
#define TR_TCB_N    600UL
#define TR_TCB_SZ   0x150UL
#define TR_TCB_END  (TR_TCB_BASE + TR_TCB_N * TR_TCB_SZ)

static int trace_name(unsigned char *t, u64 va, char *nm) {
    if (va < TR_TCB_BASE || va >= TR_TCB_END) return 0;
    u64 off = va - TR_TCB_BASE;
    if (off % TR_TCB_SZ) return 0;
    unsigned char *p = t + (u32)off;
    int k = 0;
    for (; k < 8; k++) {
        unsigned char ch = p[0x140 + k];
        if (ch == 0) break;
        if (ch < 0x20 || ch > 0x7e) return 0;
        nm[k] = (char)ch;
    }
    nm[k] = 0;
    return k > 0;
}

static int do_trace(i64 dur_ms, i64 hz) {
    if (dur_ms < 200) dur_ms = 200;
    if (dur_ms > 60000) dur_ms = 60000;
    if (hz < 10) hz = 10;
    if (hz > 500) hz = 500;
    i64 step = 1000 / hz;
    if (step < 2) step = 2;
    i64 nsamples = dur_ms / step;
    if (nsamples < 1) nsamples = 1;
    i64 fd = open_dev("/dev/exmem", 0);
    if (fd < 0) { outs("TRACE ERR open\n"); return 3; }
    u64 curpa = 0x417D295A0UL;
    unsigned char *tm = (unsigned char *)map_dev(fd, TR_TCB_PA, TR_TCB_N * TR_TCB_SZ);
    unsigned char *cm = (unsigned char *)map_dev(fd, curpa, 24);
    if (!tm || !cm) { outs("TRACE ERR mmap\n"); sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0); return 4; }
    unsigned char *t = tm + (TR_TCB_PA & 0xfffUL);
    unsigned char *cp = cm + (curpa & 0xfffUL);
    u64 prev[3] = {0, 0, 0};
    int first = 1;
    u64 switches = 0;
    u64 t0 = mono_ms();
    for (i64 s = 0; s < nsamples; s++) {
        u64 cur[3] = {rd64(cp), rd64(cp + 8), rd64(cp + 16)};
        u64 now = mono_ms();
        u64 rel = now >= t0 ? now - t0 : 0;
        for (int c = 0; c < 3; c++) {
            if (first || cur[c] != prev[c]) {
                char nm[10];
                int ok = trace_name(t, cur[c], nm);
                outs("TR "); out_dec(rel); outs(" "); out_dec((u64)c); outs(" ");
                if (ok) outs(nm);
                else { outs("?"); out_hex_inline(cur[c]); }
                outs("\n");
                prev[c] = cur[c];
                switches++;
            }
        }
        first = 0;
        if (s + 1 < nsamples) {
            u64 target = t0 + (u64)(s + 1) * (u64)step;
            u64 cur_ms = mono_ms();
            if (target > cur_ms) sleep_ms((i64)(target - cur_ms));
        }
    }
    u64 elapsed = mono_ms() >= t0 ? mono_ms() - t0 : 0;
    outs("TRACE samples="); out_dec((u64)nsamples);
    outs(" elapsed_ms="); out_dec(elapsed);
    outs(" hz="); out_dec((u64)hz);
    outs(" step_ms="); out_dec((u64)step);
    outs(" switches="); out_dec(switches);
    outs("\n");
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
    return 0;
}

/* rdy: single-process, read-only ready-queue validation snapshot.
 * Reads heads+B+A region (0x417D294A0, 0x11B8) then the 600-slot TCB pool
 * (0x417D7D010, 0x31380) in one process, with up to RDY_MAX_TRIES in-process
 * retries until a consistent (untorn) snapshot is captured. */
#define RDY_REG_PA   0x417D294A0UL
#define RDY_REG_LEN  0x11B8UL
#define RDY_TCB_PA   0x417D7D010UL
#define RDY_TCB_N    600UL
#define RDY_TCB_SZ   0x150UL
#define RDY_TCB_BASE 0x117D7D010UL
#define RDY_HEAD_BASE 0x117D295F0UL
#define RDY_B_OFF    0x100UL
#define RDY_HEAD_OFF 0x150UL
#define RDY_A_OFF    0x1198UL
#define RDY_MAX_TRIES 8

static int do_rdy(void) {
    i64 fd = open_dev("/dev/exmem", 0);
    if (fd < 0) { outs("RDY ERR open\n"); return 3; }
    unsigned char *rm = (unsigned char *)map_dev(fd, RDY_REG_PA, RDY_REG_LEN);
    unsigned char *tm = (unsigned char *)map_dev(fd, RDY_TCB_PA, RDY_TCB_N * RDY_TCB_SZ);
    if (!rm || !tm) { outs("RDY ERR mmap\n"); sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0); return 4; }
    unsigned char *r = rm + (RDY_REG_PA & 0xfffUL);
    unsigned char *t = tm + (RDY_TCB_PA & 0xfffUL);
    static unsigned char st[600], pr[600];
    static unsigned long nx[600], pv[600];
    static char nm[600][12];
    static int s1[600], ring[600], run[600];
    static u64 hnext[255], hprev[255], bval[3], aval[3];
    static int tmp[600];
    int hist[9];
    int nonempty = 0, errs = 0;
    int ns1 = 0, nr = 0, nrdy = 0, equal = 1, b_ok = 1, b_ring = 1;
    int attempts = 0;

    for (int attempt = 1; attempt <= RDY_MAX_TRIES; attempt++) {
        attempts = attempt;
        for (int k = 0; k < 9; k++) hist[k] = 0;
        for (int c = 0; c < 3; c++) { bval[c] = rd64(r + RDY_B_OFF + 8 * c); aval[c] = rd64(r + RDY_A_OFF + 8 * c); }
        for (int idx = 0; idx < 255; idx++) {
            hnext[idx] = rd64(r + RDY_HEAD_OFF + (u64)idx * 16UL);
            hprev[idx] = rd64(r + RDY_HEAD_OFF + (u64)idx * 16UL + 8);
        }
        for (u64 i = 0; i < RDY_TCB_N; i++) {
            unsigned char *q = t + i * RDY_TCB_SZ;
            st[i] = q[0x43]; pr[i] = q[0x42];
            nx[i] = rd64(q); pv[i] = rd64(q + 8);
            if (st[i] < 9) hist[st[i]]++;
            s1[i] = (st[i] == 1); ring[i] = 0; run[i] = 0;
        }
        nonempty = 0; errs = 0;
        for (int idx = 0; idx < 255; idx++) {
            u64 head = RDY_HEAD_BASE + (u64)idx * 16UL;
            u64 next = hnext[idx];
            u64 prev = hprev[idx];
            if (next == head && prev == head) continue;
            nonempty++;
            int n = 0, ok = 1;
            u64 cur = next, prevaddr = head;
            while (cur != head && n <= 600) {
                if (cur < RDY_TCB_BASE || cur >= RDY_TCB_BASE + RDY_TCB_N * RDY_TCB_SZ) { ok = 0; break; }
                u64 off = cur - RDY_TCB_BASE; if (off % RDY_TCB_SZ) { ok = 0; break; }
                int j = (int)(off / RDY_TCB_SZ);
                if (st[j] != 1 || pr[j] != (unsigned char)idx || pv[j] != prevaddr) { ok = 0; break; }
                int dup = 0; for (int x = 0; x < n; x++) if (tmp[x] == j) dup = 1;
                if (dup) { ok = 0; break; }
                if (n < 600) tmp[n++] = j;
                prevaddr = cur; cur = nx[j];
            }
            if (cur != head) ok = 0;
            if (!ok) { errs++; continue; }
            for (int x = 0; x < n; x++) { ring[tmp[x]] = 1; }
        }
        ns1 = 0; nr = 0; equal = 1;
        for (int i = 0; i < 600; i++) {
            if (s1[i]) { ns1++; if (!ring[i]) equal = 0; }
            if (ring[i]) { nr++; if (!s1[i]) equal = 0; }
        }
        b_ok = 1; b_ring = 1;
        for (int c = 0; c < 3; c++) {
            int j = -1;
            u64 b = bval[c];
            if (b >= RDY_TCB_BASE && b < RDY_TCB_BASE + RDY_TCB_N * RDY_TCB_SZ && (b - RDY_TCB_BASE) % RDY_TCB_SZ == 0)
                j = (int)((b - RDY_TCB_BASE) / RDY_TCB_SZ);
            if (j < 0 || st[j] != 1) b_ok = 0;
            if (j < 0 || !ring[j]) b_ring = 0;
        }
        if (equal && errs == 0 && b_ok && b_ring) break;
        if (attempt < RDY_MAX_TRIES) sleep_ms(2);
    }

    for (u64 i = 0; i < RDY_TCB_N; i++) {
        unsigned char *q = t + i * RDY_TCB_SZ;
        int k = 0; for (; k < 8; k++) { unsigned char ch = q[0x140 + k]; if (!ch) break; nm[i][k] = (char)ch; }
        nm[i][k] = 0; if (!k) { nm[i][0] = '?'; nm[i][1] = 0; }
    }
    for (int idx = 0; idx < 255; idx++) {
        u64 head = RDY_HEAD_BASE + (u64)idx * 16UL;
        u64 next = hnext[idx];
        u64 prev = hprev[idx];
        if (next == head && prev == head) continue;
        int n = 0, ok = 1;
        u64 cur = next, prevaddr = head;
        while (cur != head && n <= 600) {
            if (cur < RDY_TCB_BASE || cur >= RDY_TCB_BASE + RDY_TCB_N * RDY_TCB_SZ) { ok = 0; break; }
            u64 off = cur - RDY_TCB_BASE; if (off % RDY_TCB_SZ) { ok = 0; break; }
            int j = (int)(off / RDY_TCB_SZ);
            if (st[j] != 1 || pr[j] != (unsigned char)idx || pv[j] != prevaddr) { ok = 0; break; }
            int dup = 0; for (int x = 0; x < n; x++) if (tmp[x] == j) dup = 1;
            if (dup) { ok = 0; break; }
            if (n < 600) tmp[n++] = j;
            prevaddr = cur; cur = nx[j];
        }
        if (cur != head || !ok) continue;
        outs("RDY RING idx="); out_dec((u64)idx); outs(" n="); out_dec((u64)n); outs(" names=");
        for (int x = 0; x < n; x++) { if (x) outs(","); outs(nm[tmp[x]]); }
        outs("\n");
    }
    outs("RDY hist");
    static const int sv[6] = {0,1,2,4,6,8};
    for (int k = 0; k < 6; k++) { outs(" "); out_dec((u64)sv[k]); outs("="); out_dec((u64)hist[sv[k]]); }
    outs("\nRDY state1="); out_dec((u64)ns1); outs(" ring_members="); out_dec((u64)nr);
    outs(" equal="); out_dec((u64)equal); outs(" nonempty_heads="); out_dec((u64)nonempty);
    outs(" ring_errors="); out_dec((u64)errs);
    outs(" b_all_state1="); out_dec((u64)b_ok); outs(" b_all_in_ring="); out_dec((u64)b_ring);
    outs(" attempts="); out_dec((u64)attempts);
    outs("\n");
    for (int c = 0; c < 3; c++) {
        u64 b = bval[c];
        int j = -1;
        if (b >= RDY_TCB_BASE && b < RDY_TCB_BASE + RDY_TCB_N * RDY_TCB_SZ && (b - RDY_TCB_BASE) % RDY_TCB_SZ == 0)
            j = (int)((b - RDY_TCB_BASE) / RDY_TCB_SZ);
        outs("RDY B "); out_dec((u64)c); outs(" ");
        if (j >= 0) { outs(nm[j]); outs(" state="); out_dec(st[j]); outs(" pri="); out_dec(pr[j]); outs(" rdy="); out_dec(ring[j]); }
        else { outs("? state=0 pri=0 rdy=0"); }
        outs(" run=1\n");
    }
    for (int c = 0; c < 3; c++) {
        u64 b = bval[c];
        if (b >= RDY_TCB_BASE && b < RDY_TCB_BASE + RDY_TCB_N * RDY_TCB_SZ && (b - RDY_TCB_BASE) % RDY_TCB_SZ == 0)
            run[(b - RDY_TCB_BASE) / RDY_TCB_SZ] = 1;
    }
    nrdy = 0;
    for (int i = 0; i < 600; i++) if (s1[i] && !run[i]) nrdy++;
    outs("RDY RDY n="); out_dec((u64)nrdy); outs(" names=");
    int first = 1;
    for (int i = 0; i < 600; i++) if (s1[i] && !run[i]) { if (!first) outs(","); first = 0; outs(nm[i]); }
    outs("\nRDY STATE1 n="); out_dec((u64)ns1); outs(" names="); first = 1;
    for (int i = 0; i < 600; i++) if (s1[i]) { if (!first) outs(","); first = 0; outs(nm[i]); }
    outs("\nRDY END\n");
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
    return 0;
}

int main(i64 argc, char **argv) {
    if (argc >= 2 && streq(argv[1], "tick")) {
        int with_mem = (argc >= 3 && streq(argv[2], "mem")) ? 1 : 0;
        return do_tick(with_mem);
    }
    if (argc >= 2 && streq(argv[1], "mem")) {
        return do_mem();
    }
    if (argc >= 2 && streq(argv[1], "hw")) {
        i64 dur = argc > 2 ? (i64)pnum(argv[2]) : 0;
        i64 hz = argc > 3 ? (i64)pnum(argv[3]) : 500;
        return do_hw(dur, hz);
    }
    if (argc >= 2 && streq(argv[1], "states")) {
        i64 dur = argc > 2 ? (i64)pnum(argv[2]) : 3000;
        i64 hz = argc > 3 ? (i64)pnum(argv[3]) : 20;
        return do_states(dur, hz);
    }
    if (argc >= 2 && streq(argv[1], "rdy")) {
        return do_rdy();
    }
    if (argc >= 2 && streq(argv[1], "trace")) {
        i64 dur = argc > 2 ? (i64)pnum(argv[2]) : 5000;
        i64 hz = argc > 3 ? (i64)pnum(argv[3]) : 200;
        return do_trace(dur, hz);
    }
    if (argc < 5) {
        outs("usage: readmem v2.8-bot probe|dump|hex <dev> <flags> <pa> [len/iters] [flush] | tick [mem] | mem | hw [ms] [hz] | states <ms> [hz] | trace <ms> [hz] | rdy\n");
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
