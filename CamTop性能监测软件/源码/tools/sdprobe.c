/* SD probe for DC-S5M2X console (aarch64, static, no libc).
 * Read-only test of /dev/sdd0 ioctl 0xC0105D0E (read sectors) using a physical
 * buffer obtained from /proc/self/pagemap. Does not write the card.
 *
 * usage: sdprobe pagemap
 *        sdprobe read [power]
 */
typedef unsigned long u64;
typedef long i64;
typedef unsigned int u32;

static i64 sys6(i64 n, i64 a, i64 b, i64 c, i64 d, i64 e, i64 f) {
    register i64 x8 __asm__("x8") = n;
    register i64 x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c;
    register i64 x3 __asm__("x3") = d, x4 __asm__("x4") = e, x5 __asm__("x5") = f;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory");
    return x0;
}
#define O_RDONLY 0
#define O_RDWR 2
#define O_CLOEXEC 0x80000
#define PROT_READ 1
#define PROT_WRITE 2
#define MAP_SHARED 1
#define MAP_PRIVATE 2
#define MAP_ANONYMOUS 0x20
#define AT_FDCWD -100
#define SYS_OPENAT 56
#define SYS_CLOSE 57
#define SYS_READ 63
#define SYS_WRITE 64
#define SYS_IOCTL 29
#define SYS_MMAP 222
#define SYS_MUNMAP 215

static void outs(const char *s) { i64 n = 0; while (s[n]) n++; sys6(SYS_WRITE, 1, (i64)s, n, 0, 0, 0); }
static void out_num(i64 v) {
    char b[24]; int i = 0;
    if (v < 0) { outs("-"); v = -v; }
    if (!v) b[i++] = '0';
    while (v) { b[i++] = (char)('0' + v % 10); v /= 10; }
    char o[24]; int j = 0; while (i) o[j++] = b[--i];
    o[j++] = '\n'; sys6(SYS_WRITE, 1, (i64)o, j, 0, 0, 0);
}
static void out_hex(u64 v) {
    char b[19]; const char *h = "0123456789abcdef";
    b[0]='0'; b[1]='x';
    for (int i = 0; i < 16; i++) b[2 + i] = h[(v >> (60 - 4 * i)) & 15];
    b[18] = '\n'; sys6(SYS_WRITE, 1, (i64)b, 19, 0, 0, 0);
}
static void out_hex_nl(const char *tag, u64 v) { outs(tag); out_hex(v); }
static void out_bytes(const char *tag, const unsigned char *p, int n) {
    static const char h[] = "0123456789abcdef";
    char line[140]; int k = 0;
    while (tag[k]) { line[k] = tag[k]; k++; }
    line[k++] = ' ';
    for (int i = 0; i < n && k + 3 < 138; i++) {
        line[k++] = h[p[i] >> 4]; line[k++] = h[p[i] & 15];
        if ((i & 15) == 15) line[k++] = ' ';
    }
    line[k++] = '\n';
    sys6(SYS_WRITE, 1, (i64)line, k, 0, 0, 0);
}
static i64 openat(const char *p, i64 flags) { return sys6(SYS_OPENAT, AT_FDCWD, (i64)p, flags | O_CLOEXEC, 0, 0, 0); }
static i64 read_fd(i64 fd, void *buf, u64 n) { return sys6(SYS_READ, fd, (i64)buf, (i64)n, 0, 0, 0); }
static u64 pnum(const char *s) {
    int base = 10; if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) { base = 16; s += 2; }
    u64 v = 0;
    for (; *s; s++) {
        char c = *s; int d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (base == 16 && c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else if (base == 16 && c >= 'A' && c <= 'F') d = c - 'A' + 10;
        else break;
        v = v * (u64)base + (u64)d;
    }
    return v;
}
static int streq(const char *a, const char *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }

struct sd_arg { u64 buf; u32 count; u32 sector; };

static u64 va_to_pa(u64 va, u64 *entry_out) {
    i64 fd = openat("/proc/self/pagemap", O_RDONLY);
    if (fd < 0) { outs("pagemap open fail "); out_num(-fd); return 0; }
    u64 off = (va >> 12) * 8;
    u64 ent = 0;
    i64 n = sys6(67 /*pread64*/, fd, (i64)&ent, 8, (i64)off, 0, 0);
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
    if (entry_out) *entry_out = ent;
    if (n != 8) return 0;
    if (!(ent >> 63)) return 0;
    u64 pfn = ent & ((1ULL << 55) - 1);
    if (!pfn) return 0;
    return (pfn << 12) | (va & 0xfff);
}

static void probe_pagemap(void) {
    u64 len = 4096;
    i64 p = sys6(SYS_MMAP, 0, (i64)len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if ((u64)p >= (u64)-4095) { outs("mmap fail\n"); return; }
    volatile char *buf = (volatile char *)p;
    for (u64 i = 0; i < len; i += 4096) buf[i] = 0x5a;
    u64 ent = 0;
    u64 pa = va_to_pa((u64)p, &ent);
    outs("va="); out_hex((u64)p);
    outs("pagemap="); out_hex(ent);
    outs("pa="); out_hex(pa);
}

static void probe_open(void) {
    const char *devs[2] = {"/dev/sdd0", "/dev/sdd1"};
    u64 flags[7] = {0, 2, 0x101002, 0x800, 0x80002, 0x101002 | 0x800, 0x100002};
    for (int d = 0; d < 2; d++) {
        for (int f = 0; f < 7; f++) {
            i64 fd = openat(devs[d], (i64)flags[f]);
            outs(devs[d]); outs(" flags="); out_hex(flags[f]);
            outs(" rc="); out_num(fd);
            if (fd >= 0) sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
            struct ts { i64 s; i64 n; } t = {0, 100000000};
            sys6(101, (i64)&t, 0, 0, 0, 0, 0);
        }
    }
}

static void probe_read(int power) {
    u64 len = 4096;
    i64 p = sys6(SYS_MMAP, 0, (i64)len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if ((u64)p >= (u64)-4095) { outs("mmap fail\n"); return; }
    unsigned char *buf = (unsigned char *)p;
    for (u64 i = 0; i < len; i++) buf[i] = 0xAA;
    u64 ent = 0;
    u64 pa = va_to_pa((u64)p, &ent);
    outs("va="); out_hex((u64)p);
    outs("pagemap="); out_hex(ent);
    outs("pa="); out_hex(pa);

    const char *devs[2] = {"/dev/sdd0", "/dev/sdd1"};
    i64 fd = -1;
    for (int di = 0; di < 2 && fd < 0; di++) {
        fd = openat(devs[di], O_RDWR);
        outs(devs[di]); outs(" open rc="); out_num(fd);
    }
    if (fd < 0) return;
    if (power) {
        i64 r = sys6(SYS_IOCTL, fd, 0x40045D02, 0, 0, 0, 0);
        outs("power_rc="); out_num(r);
    }
    struct sd_arg a;
    a.buf = pa; a.count = 1; a.sector = 0;
    i64 r = sys6(SYS_IOCTL, fd, 0xC0105D0E, (i64)&a, 0, 0, 0);
    outs("read(PA) rc="); out_num(r);
    out_bytes("buf:", buf, 32);
    int ok = (buf[0] == 0xEB && buf[3] == 0x45 && buf[4] == 0x58 && buf[5] == 0x46);
    outs(ok ? "PBR_EXFAT=YES\n" : "PBR_EXFAT=NO\n");

    for (u64 i = 0; i < 64; i++) buf[i] = 0xBB;
    struct sd_arg v;
    v.buf = (u64)p; v.count = 1; v.sector = 0;
    i64 r2 = sys6(SYS_IOCTL, fd, 0xC0105D0E, (i64)&v, 0, 0, 0);
    outs("read(VA) rc="); out_num(r2);
    out_bytes("bufVA:", buf, 32);
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
}

int main(i64 argc, char **argv) {
    if (argc < 2) { outs("usage: sdprobe pagemap|read [power]\n"); return 2; }
    if (streq(argv[1], "pagemap")) { probe_pagemap(); return 0; }
    if (streq(argv[1], "open")) { probe_open(); return 0; }
    if (streq(argv[1], "read")) { probe_read(argc > 2 && streq(argv[2], "power")); return 0; }
    outs("unknown\n");
    return 2;
}
