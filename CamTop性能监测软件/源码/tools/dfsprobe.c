/* Minimal DFS client probe for DC-S5M2X console (aarch64, static, no libc).
 * Speaks the 0xd0-byte request/response protocol on /tmp/unix_sockstream_dfslib.
 * Read-only: only uses opcodes Open(0x53), GetGeoInfo(0x57), SectorRead(0x55).
 *
 * usage: dfsprobe open <dev>
 *        dfsprobe geo <dev>
 *        dfsprobe read <dev> <sector> <count>
 */
typedef unsigned long u64;
typedef long i64;
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

static i64 sys6(i64 n, i64 a, i64 b, i64 c, i64 d, i64 e, i64 f) {
    register i64 x8 __asm__("x8") = n;
    register i64 x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c;
    register i64 x3 __asm__("x3") = d, x4 __asm__("x4") = e, x5 __asm__("x5") = f;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory");
    return x0;
}
#define SYS_SOCKET 198
#define SYS_CONNECT 203
#define SYS_CLOSE 57
#define SYS_READ 63
#define SYS_WRITE 64
#define SYS_MMAP 222
#define O_RDONLY 0
#define AT_FDCWD -100
#define SYS_OPENAT 56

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
    b[0] = '0'; b[1] = 'x';
    for (int i = 0; i < 16; i++) b[2 + i] = h[(v >> (60 - 4 * i)) & 15];
    b[18] = '\n'; sys6(SYS_WRITE, 1, (i64)b, 19, 0, 0, 0);
}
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
static int streq(const char *a, const char *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }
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

static u64 va_to_pa(u64 va, u64 *entry_out) {
    i64 fd = sys6(SYS_OPENAT, AT_FDCWD, (i64)"/proc/self/pagemap", O_RDONLY, 0, 0, 0);
    if (fd < 0) { outs("pagemap open fail "); out_num(-fd); return 0; }
    u64 off = (va >> 12) * 8;
    u64 ent = 0;
    i64 n = sys6(67 /*pread64*/, fd, (i64)&ent, 8, (i64)off, 0, 0);
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
    if (entry_out) *entry_out = ent;
    if (n != 8 || !(ent >> 63)) return 0;
    u64 pfn = ent & ((1ULL << 55) - 1);
    if (!pfn) return 0;
    return (pfn << 12) | (va & 0xfff);
}

struct sockaddr_un { u16 sun_family; char sun_path[108]; };

static i64 dfs_connect(void) {
    i64 fd = sys6(SYS_SOCKET, 1 /*AF_UNIX*/, 1 /*SOCK_STREAM*/, 0, 0, 0, 0);
    if (fd < 0) { outs("socket fail "); out_num(-fd); return -1; }
    struct sockaddr_un sa;
    const char *p = "/tmp/unix_sockstream_dfslib";
    int i = 0;
    sa.sun_family = 1;
    while (p[i] && i < 107) { sa.sun_path[i] = p[i]; i++; }
    sa.sun_path[i] = 0;
    i64 r = sys6(SYS_CONNECT, fd, (i64)&sa, 2 + i + 1, 0, 0, 0);
    if (r < 0) { outs("connect fail "); out_num(-r); sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0); return -1; }
    return fd;
}

static int recv_exact(i64 fd, unsigned char *buf, int n) {
    int got = 0;
    while (got < n) {
        i64 r = sys6(SYS_READ, fd, (i64)(buf + got), n - got, 0, 0, 0);
        if (r <= 0) return -1;
        got += (int)r;
    }
    return 0;
}

static i64 dfs_xfer(i64 fd, unsigned char *req, unsigned char *resp) {
    i64 w = sys6(SYS_WRITE, fd, (i64)req, 0xd0, 0, 0, 0);
    if (w != 0xd0) { outs("write fail "); out_num(w); return -1; }
    for (int i = 0; i < 0xd0; i++) resp[i] = 0;
    if (recv_exact(fd, resp, 0xd0) != 0) { outs("read fail\n"); return -1; }
    return 0;
}

static void show_resp(const char *tag, unsigned char *resp, unsigned char *buf) {
    outs(tag); outs(" resp0="); out_num(*(u32 *)(resp + 0x00));
    outs(tag); outs(" status="); out_num(*(u16 *)(resp + 0xc0));
    outs(tag); outs(" op="); out_hex(*(u32 *)(resp + 0xc));
    if (buf) {
        out_bytes("  buf:", buf, 32);
        int ok = (buf[0] == 0xEB && buf[3] == 0x45 && buf[4] == 0x58 && buf[5] == 0x46);
        outs(ok ? "  PBR_EXFAT=YES\n" : "  PBR_EXFAT=NO\n");
    }
}

static int run_all(u64 dev) {
    unsigned char buf[4096];
    for (int i = 0; i < 4096; i++) buf[i] = 0xAA;
    u64 pa = va_to_pa((u64)buf, 0);
    outs("buf_pa="); out_hex(pa);
    if (!pa) return 4;
    i64 fd = dfs_connect();
    if (fd < 0) return 5;
    unsigned char req[0xd0], resp[0xd0];
    /* Open */
    for (int i = 0; i < 0xd0; i++) req[i] = 0;
    *(u32 *)(req + 0x00) = 1; *(u32 *)(req + 0x10) = 0x53; *(u32 *)(req + 0x18) = (u32)dev; *(u64 *)(req + 0xc0) = (u64)req;
    if (dfs_xfer(fd, req, resp) != 0) { return 6; }
    show_resp("OPEN", resp, 0);
    /* Geo */
    for (int i = 0; i < 0xd0; i++) req[i] = 0;
    *(u32 *)(req + 0x00) = 1; *(u32 *)(req + 0x10) = 0x57; *(u32 *)(req + 0x18) = (u32)dev; *(u64 *)(req + 0xc0) = (u64)req;
    if (dfs_xfer(fd, req, resp) != 0) { return 6; }
    show_resp("GEO", resp, 0);
    out_bytes("  geo:", resp + 0x20, 32);
    /* Read sector 0 */
    for (int i = 0; i < 0xd0; i++) req[i] = 0;
    *(u32 *)(req + 0x00) = 1; *(u32 *)(req + 0x10) = 0x55; *(u32 *)(req + 0x18) = (u32)dev;
    *(u64 *)(req + 0x20) = pa; *(u32 *)(req + 0x28) = 512; *(u32 *)(req + 0x2c) = 0;
    *(u64 *)(req + 0xc0) = (u64)req;
    if (dfs_xfer(fd, req, resp) != 0) { return 6; }
    show_resp("READ0", resp, buf);
    /* Read sector 1 */
    for (int i = 0; i < 512; i++) buf[i] = 0xBB;
    for (int i = 0; i < 0xd0; i++) req[i] = 0;
    *(u32 *)(req + 0x00) = 1; *(u32 *)(req + 0x10) = 0x55; *(u32 *)(req + 0x18) = (u32)dev;
    *(u64 *)(req + 0x20) = pa; *(u32 *)(req + 0x28) = 512; *(u32 *)(req + 0x2c) = 1;
    *(u64 *)(req + 0xc0) = (u64)req;
    if (dfs_xfer(fd, req, resp) != 0) { return 6; }
    show_resp("READ1", resp, buf);
    /* Close */
    for (int i = 0; i < 0xd0; i++) req[i] = 0;
    *(u32 *)(req + 0x00) = 1; *(u32 *)(req + 0x10) = 0x54; *(u32 *)(req + 0x18) = (u32)dev; *(u64 *)(req + 0xc0) = (u64)req;
    if (dfs_xfer(fd, req, resp) == 0) show_resp("CLOSE", resp, 0);
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
    return 0;
}

int main(i64 argc, char **argv) {
    if (argc < 3) { outs("usage: dfsprobe open|geo|read <dev> [sector count]\n"); return 2; }
    int op = 0;
    int all = streq(argv[1], "all");
    if (streq(argv[1], "open")) op = 0x53;
    else if (streq(argv[1], "geo")) op = 0x57;
    else if (streq(argv[1], "read")) op = 0x55;
    else if (!all) { outs("unknown op\n"); return 2; }
    u64 dev = pnum(argv[2]);
    if (all) return run_all(dev);

    unsigned char *buf = 0;
    u64 pa = 0;
    u64 sector = 0, count = 0;
    if (op == 0x55) {
        if (argc < 5) { outs("read needs sector count\n"); return 2; }
        sector = pnum(argv[3]);
        count = pnum(argv[4]); /* byte length */
        i64 p = sys6(SYS_MMAP, 0, 4096 * 4, 3 /*RW*/, 0x22 /*PRIVATE|ANON*/, -1, 0);
        if ((u64)p >= (u64)-4095) { outs("mmap fail\n"); return 3; }
        buf = (unsigned char *)p;
        for (int i = 0; i < 4096 * 4; i++) buf[i] = 0xAA;
        u64 ent = 0;
        pa = va_to_pa((u64)p, &ent);
        outs("buf_va="); out_hex((u64)p);
        outs("pagemap="); out_hex(ent);
        outs("buf_pa="); out_hex(pa);
        if (!pa) { outs("no PA\n"); return 4; }
    }

    i64 fd = dfs_connect();
    if (fd < 0) return 5;

    unsigned char req[0xd0], resp[0xd0];
    for (int i = 0; i < 0xd0; i++) req[i] = 0;
    *(u32 *)(req + 0x00) = 1;
    *(u32 *)(req + 0x10) = op;
    *(u32 *)(req + 0x18) = (u32)dev;
    if (op == 0x57) {
        *(u64 *)(req + 0x30) = (u64)buf; /* ignored by server; response data copied below */
    } else if (op == 0x55) {
        *(u64 *)(req + 0x20) = pa;
        *(u32 *)(req + 0x28) = (u32)count;
        *(u32 *)(req + 0x2c) = (u32)sector;
    }
    *(u64 *)(req + 0xc0) = (u64)req;

    if (dfs_xfer(fd, req, resp) != 0) { sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0); return 6; }
    outs("resp0="); out_num(*(u32 *)(resp + 0x00));
    outs("resp_status="); out_num(*(u16 *)(resp + 0xc0));
    outs("resp_op="); out_hex(*(u32 *)(resp + 0xc));
    if (op == 0x57) {
        out_bytes("geo:", resp + 0x20, 32);
    } else if (op == 0x55) {
        out_bytes("buf:", buf, 32);
        int ok = (buf[0] == 0xEB && buf[3] == 0x45 && buf[4] == 0x58 && buf[5] == 0x46);
        outs(ok ? "PBR_EXFAT=YES\n" : "PBR_EXFAT=NO\n");
    }
    sys6(SYS_CLOSE, fd, 0, 0, 0, 0, 0);
    return 0;
}
