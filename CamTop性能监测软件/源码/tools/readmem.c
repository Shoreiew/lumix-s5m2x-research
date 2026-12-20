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

/* hw: optional, read-only MMIO status probe. Kept separate from `mem` so a
 * denied/unsupported mapping can never disrupt the high-frequency sampler.
 * Sources (GPL/443):
 *   GPU2D  0x16E00000 + 0x004 HI_IDLE_STATE (bits FE/DE/PE/SH/PA/SE/RA/TX/VG/IM/FP/TS = 0..11),
 *          +0x018 CHIP_IDENTITY, +0x020 CHIP_MODEL (expect 0x355).
 *   CNN    0x1D0000C4 CNN_CTRL1: bit0 CSYSACK, bit4 CACTIVE.
 *   XM6    0x1D000054 PSUMON0: LPACK0 b0, LPACT0 b1, DSPIDLE0 b2, CORIDLE0 b3,
 *          LPACK1 b16, LPACT1 b17, DSPIDLE1 b18, CORIDLE1 b19 (CORIDLE=1 idle).
 * Tries /dev/mem first, then /dev/exmem. Never writes a device register. */
static int do_hw(void) {
    i64 mfd = open_dev("/dev/mem", 0);
    i64 efd = open_dev("/dev/exmem", 0);
    unsigned char *gm = 0, *dm = 0;
    const char *gdev = "none", *ddev = "none";
    if (mfd >= 0) {
        gm = (unsigned char *)map_dev(mfd, 0x16E00000UL, 0x1000);
        dm = (unsigned char *)map_dev(mfd, 0x1D000000UL, 0x100);
        if (gm || dm) { gdev = "mem"; ddev = "mem"; }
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
    outs("HW");
    outs(" gpu_ok="); out_dec(gm ? 1 : 0);
    if (gm) {
        u32 idle = rd32(gm + 0x004), chip = rd32(gm + 0x018), model = rd32(gm + 0x020);
        outs(" gpu_dev="); outs(gdev);
        outs(" gpu_idle="); out_dec(idle);
        outs(" gpu_chip="); out_dec(chip);
        outs(" gpu_model="); out_dec(model);
    }
    outs(" npu_ok="); out_dec(dm ? 1 : 0);
    if (dm) {
        u32 psumon = rd32(dm + 0x054), ctrl1 = rd32(dm + 0x0C4);
        outs(" dsp_dev="); outs(ddev);
        outs(" psumon="); out_dec(psumon);
        outs(" cnn_ctrl1="); out_dec(ctrl1);
    }
    outs("\n");
    if (mfd >= 0) sys6(SYS_CLOSE, mfd, 0, 0, 0, 0, 0);
    if (efd >= 0) sys6(SYS_CLOSE, efd, 0, 0, 0, 0, 0);
    return 0;
}

/* states: read-only wait/Q2 analysis. Samples the TCB queue links and the
 * active/current array B (0x4_17D295A0, verified by 579/580) at ~20 Hz.
 * Classification (inferred; revised 2026-12-20 — see cpu-wait-recheck-20261220.md):
 *   RUN  = task equals an active/current pointer in B[0..2];
 *   Q2   = next/prev chain ends in [0x117D29500, 0x117D2A638) — formerly labelled
 *          READY, but recheck showed this is NOT a CPU-ready queue: ~192 tasks
 *          with a_ticks=0/busy=0 sit at Q2=100%, and Q2 sums exceed idle time on
 *          CPU0. Treat Q2 as "unclassified wait (old ready)", never as CPU queue;
 *   WAIT = chain ends at a mailbox/semaphore/queue object outside that region
 *          (e.g. IAFPTSK -> 0x117DD5710, IAOPTSK -> 0x117DD5750, TSK1042 -> 0x117DD1D90);
 *   OTHER = self-linked / zero / unclassified.
 * TCB +0x20 is a creation attribute (248), NOT a runtime state and not used.
 * Output is a sampling estimate; busy% still comes from the idle counters.
 * CPU-occupancy queueing is NOT measurable from these labels yet. */
#define ST_TCB_BASE 0x117D7D2B0UL
#define ST_TCB_END  (0x117D7D2B0UL + 508UL * 0x150UL)
#define ST_Q2_LO 0x117D29500UL
#define ST_Q2_HI 0x117D2A638UL

static u64 st_chain_end(unsigned char *t, u64 start, int use_next) {
    u64 x = start;
    for (int step = 0; step < 600; step++) {
        if (x < ST_TCB_BASE || x >= ST_TCB_END) return x;
        u64 off = x - ST_TCB_BASE;
        if (off % 0x150UL) return x;
        x = rd64(t + (u32)(off + (use_next ? 0 : 8)));
    }
    return x;
}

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
    if (!tm || !cm) { outs("STATE ERR mmap\n"); return 4; }
    unsigned char *t = tm + 0x2B0;
    unsigned char *cp = cm + (curpa & 0xfffUL);
    static u32 cnt[508][4];
    static u16 wake[508];
    static u8 prev[508];
    for (int i = 0; i < 508; i++) {
        cnt[i][0] = cnt[i][1] = cnt[i][2] = cnt[i][3] = 0;
        wake[i] = 0; prev[i] = 255;
    }
    for (int s = 0; s < nsamples; s++) {
        u64 cur[3] = {rd64(cp), rd64(cp + 8), rd64(cp + 16)};
        for (int i = 0; i < 508; i++) {
            unsigned char *p = t + i * 0x150;
            u32 tid = rd32(p + 0x10);
            if ((tid >> 24) != 1 || (tid & 0xffff) != (u32)(i + 3)) continue;
            u64 va = ST_TCB_BASE + (u64)i * 0x150UL;
            int st;
            if (va == cur[0] || va == cur[1] || va == cur[2]) st = 0;
            else {
                u64 tn = st_chain_end(t, va, 1);
                u64 tp = st_chain_end(t, va, 0);
                if ((tn >= ST_Q2_LO && tn < ST_Q2_HI) || (tp >= ST_Q2_LO && tp < ST_Q2_HI)) st = 1;
                else if ((tn == va && tp == va) || (tn == 0 && tp == 0)) st = 3;
                else st = 2;
            }
            cnt[i][st]++;
            if (prev[i] < 4 && (prev[i] == 2 || prev[i] == 3) && (st == 0 || st == 1)) wake[i]++;
            prev[i] = (u8)st;
        }
        if (s + 1 < nsamples) sleep_ms(step);
    }
    u64 sums[4] = {0, 0, 0, 0};
    for (int i = 0; i < 508; i++) for (int k = 0; k < 4; k++) sums[k] += cnt[i][k];
    outs("STATE samples="); out_dec((u64)nsamples); outs(" ms="); out_dec((u64)(nsamples * step));
    outs(" hz="); out_dec((u64)hz);
    static const char *sk[4] = {"run", "q2", "wait", "other"};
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
        outs("\n");
    }
    return 0;
}

int main(i64 argc, char **argv) {
    if (argc >= 2 && streq(argv[1], "mem")) {
        return do_mem();
    }
    if (argc >= 2 && streq(argv[1], "hw")) {
        return do_hw();
    }
    if (argc >= 2 && streq(argv[1], "states")) {
        i64 dur = argc > 2 ? (i64)pnum(argv[2]) : 3000;
        i64 hz = argc > 3 ? (i64)pnum(argv[3]) : 20;
        return do_states(dur, hz);
    }
    if (argc < 5) {
        outs("usage: readmem v2.5-q2 probe|dump|hex <dev> <flags> <pa> [len/iters] [flush] | mem | hw | states <ms> [hz]\n");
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
