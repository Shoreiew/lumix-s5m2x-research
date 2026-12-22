// SPDX-License-Identifier: GPL-2.0
/*
 * oh_dsoftbus_lite.c — Complete OpenHarmony DSoftBus + LUMIX Lab Camera API Server
 * for DC-S5M2X Clean Linux 6.6 LTS.
 *
 * Ports:
 *   - UDP 5684  : OpenHarmony DSoftBus CoAP LAN Discovery
 *   - TCP 37025 : Line/Binary Control Plane:
 *       PING | INFO | ICC_STATUS | CAM_PARAMS | SD_LIST
 *       SD_GET <relpath>             -> OK <bytes>\n<raw bytes>
 *       SHUTTER [press|half|release] -> sends ICC cmd 0x1001 + JSON reply
 *       SET_PARAM <key> <val>        -> sends ICC cmd 0x1002 + JSON reply
 *       LUT_LIST                     -> JSON list of /tmp/luts/*
 *       LUT_PUT <name> <bytes>       -> receives raw .cube/.vlt LUT into /tmp/luts/
 *       NAS_SYNC <url> [user:pass]   -> triggers s5m2x-nas-sync WebDAV upload
 *       QUIT
 *   - TCP 8080  : Lightweight Embedded HTTP REST & Media Server (CORS enabled):
 *       GET  /api/info
 *       GET  /api/params
 *       GET  /api/sd/list
 *       GET  /api/sd/file/<DCIM/...>  (zero-copy 64KB chunked streaming from /mnt/sd1)
 *       GET  /api/luts
 *       POST /api/shutter
 */

#include <arpa/inet.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/utsname.h>
#include <unistd.h>

#define DSOFTBUS_COAP_PORT    5684
#define DSOFTBUS_SESSION_PORT 37025
#define HTTP_API_PORT         8080
#define LUT_DIR               "/tmp/luts"
#define MAX_LUT_BYTES         (4 * 1024 * 1024)

static volatile sig_atomic_t g_running = 1;
static void on_sig(int sig) { (void)sig; g_running = 0; }

/* Shadow camera parameters (synced to RTOS via /dev/icc0) */
static struct {
    char iso[32];
    char aperture[32];
    char shutter[32];
    char wb[32];
    char active_lut[64];
    int shutter_count;
} g_cam = {
    .iso = "100",
    .aperture = "2.8",
    .shutter = "1/125",
    .wb = "auto",
    .active_lut = "V-Log",
    .shutter_count = 0,
};

static int file_exists(const char *path)
{
    struct stat st;
    return stat(path, &st) == 0;
}

static int is_safe_relpath(const char *p)
{
    if (!p || !p[0] || p[0] == '/' || strstr(p, "..") != NULL)
        return 0;
    for (const char *c = p; *c; c++) {
        if (*c == '\\' || *c == '\'' || *c == '"' || *c == ';')
            return 0;
    }
    return 1;
}

static int write_all(int fd, const void *buf, size_t len)
{
    size_t off = 0;
    while (off < len) {
        ssize_t w = write(fd, (const unsigned char *)buf + off, len - off);
        if (w <= 0) return -1;
        off += (size_t)w;
    }
    return 0;
}

/* Send an ICC message frame (8B hdr + payload) into /dev/icc0 -> 16-slot ring + SGI 15 */
static int send_icc_cmd(uint16_t type, const char *payload)
{
    int fd = open("/dev/icc0", O_RDWR);
    if (fd < 0)
        return 0;
    size_t plen = payload ? strlen(payload) : 0;
    if (plen > 120) plen = 120;
    unsigned char frame[136];
    memset(frame, 0, sizeof(frame));
    uint16_t t = type;
    uint32_t l = (uint32_t)plen;
    memcpy(frame + 0, &t, 2);
    memcpy(frame + 4, &l, 4);
    if (plen > 0)
        memcpy(frame + 8, payload, plen);
    ssize_t w = write(fd, frame, 8 + plen);
    close(fd);
    return (w == (ssize_t)(8 + plen)) ? 1 : 0;
}

static int count_sd_files(void)
{
    int cnt = 0;
    DIR *dcim = opendir("/mnt/sd1/DCIM");
    if (!dcim) return 0;
    struct dirent *d1;
    while ((d1 = readdir(dcim)) != NULL) {
        if (d1->d_name[0] == '.') continue;
        char subdir[300];
        snprintf(subdir, sizeof(subdir), "/mnt/sd1/DCIM/%.240s", d1->d_name);
        DIR *sub = opendir(subdir);
        if (!sub) continue;
        struct dirent *d2;
        while ((d2 = readdir(sub)) != NULL) {
            if (d2->d_name[0] != '.') cnt++;
        }
        closedir(sub);
    }
    closedir(dcim);
    return cnt;
}

static void build_discovery_json(char *buf, size_t sz)
{
    struct utsname u;
    memset(&u, 0, sizeof(u));
    uname(&u);
    snprintf(buf, sz,
             "{\"protocol\":\"OH-DSoftBus-Lite\","
             "\"deviceId\":\"S5M2X-MC8223X\","
             "\"deviceName\":\"LUMIX-DC-S5M2X\","
             "\"deviceType\":\"CAMERA\","
             "\"kernel\":\"%s\","
             "\"sessionPort\":%d,"
             "\"httpPort\":%d,"
             "\"rtosIcc\":%s,"
             "\"rtosIcsm\":%s,"
             "\"wifi\":\"ath10k_sdio\","
             "\"bt\":\"hci_qca_5.0\"}\n",
             u.release, DSOFTBUS_SESSION_PORT, HTTP_API_PORT,
             file_exists("/dev/icc0") ? "true" : "false",
             file_exists("/dev/icsm") ? "true" : "false");
}

static void build_cam_params_json(char *buf, size_t sz)
{
    struct utsname u;
    int fd = open("/dev/icc0", O_RDWR);
    int icc_open = (fd >= 0);
    if (fd >= 0) close(fd);
    memset(&u, 0, sizeof(u));
    uname(&u);
    snprintf(buf, sz,
             "{\"schema\":\"flow_ptp_v1\","
             "\"model\":\"DC-S5M2X\","
             "\"machineCode\":\"MC8223X\","
             "\"kernel\":\"%s\","
             "\"iso\":\"%s\","
             "\"aperture\":\"%s\","
             "\"shutter\":\"%s\","
             "\"wb\":\"%s\","
             "\"activeLut\":\"%s\","
             "\"shutterCount\":%d,"
             "\"rtosIccOpen\":%s,"
             "\"rtosIcsmPresent\":%s,"
             "\"sd1Mounted\":%s,"
             "\"sd1FileCount\":%d,"
             "\"httpApiPort\":%d}\n",
             u.release, g_cam.iso, g_cam.aperture, g_cam.shutter,
             g_cam.wb, g_cam.active_lut, g_cam.shutter_count,
             icc_open ? "true" : "false",
             file_exists("/dev/icsm") ? "true" : "false",
             file_exists("/mnt/sd1/DCIM") ? "true" : "false",
             count_sd_files(), HTTP_API_PORT);
}

static void build_sd_list_json(char *buf, size_t sz)
{
    DIR *dcim = opendir("/mnt/sd1/DCIM");
    if (!dcim) {
        snprintf(buf, sz, "{\"mounted\":false,\"files\":[]}\n");
        return;
    }
    size_t pos = (size_t)snprintf(buf, sz, "{\"mounted\":true,\"files\":[");
    int first = 1;
    struct dirent *d1;
    while ((d1 = readdir(dcim)) != NULL) {
        if (d1->d_name[0] == '.') continue;
        char subdir[300];
        snprintf(subdir, sizeof(subdir), "/mnt/sd1/DCIM/%.240s", d1->d_name);
        DIR *sub = opendir(subdir);
        if (!sub) continue;
        struct dirent *d2;
        while ((d2 = readdir(sub)) != NULL) {
            if (d2->d_name[0] == '.') continue;
            char full[560];
            struct stat st;
            snprintf(full, sizeof(full), "%s/%.240s", subdir, d2->d_name);
            if (stat(full, &st) == 0 && S_ISREG(st.st_mode)) {
                int n = snprintf(buf + pos, sz - pos,
                                 "%s{\"path\":\"DCIM/%s/%s\",\"size\":%lld,\"url\":\"/api/sd/file/DCIM/%s/%s\"}",
                                 first ? "" : ",",
                                 d1->d_name, d2->d_name, (long long)st.st_size,
                                 d1->d_name, d2->d_name);
                if (n > 0 && pos + (size_t)n < sz - 8) {
                    pos += (size_t)n;
                    first = 0;
                }
            }
        }
        closedir(sub);
    }
    closedir(dcim);
    snprintf(buf + pos, sz - pos, "]}\n");
}

static void build_lut_list_json(char *buf, size_t sz)
{
    mkdir(LUT_DIR, 0755);
    DIR *d = opendir(LUT_DIR);
    if (!d) {
        snprintf(buf, sz, "{\"luts\":[]}\n");
        return;
    }
    size_t pos = (size_t)snprintf(buf, sz, "{\"luts\":[");
    int first = 1;
    struct dirent *de;
    while ((de = readdir(d)) != NULL) {
        if (de->d_name[0] == '.') continue;
        char full[300];
        struct stat st;
        snprintf(full, sizeof(full), "%s/%.240s", LUT_DIR, de->d_name);
        if (stat(full, &st) == 0 && S_ISREG(st.st_mode)) {
            int n = snprintf(buf + pos, sz - pos, "%s{\"name\":\"%s\",\"size\":%lld}",
                             first ? "" : ",", de->d_name, (long long)st.st_size);
            if (n > 0 && pos + (size_t)n < sz - 8) {
                pos += (size_t)n;
                first = 0;
            }
        }
    }
    closedir(d);
    snprintf(buf + pos, sz - pos, "]}\n");
}

static void handle_sd_get(int cfd, const char *rel)
{
    if (!is_safe_relpath(rel)) {
        write_all(cfd, "ERR invalid_path\n", 17);
        return;
    }
    char full[512];
    snprintf(full, sizeof(full), "/mnt/sd1/%s", rel);
    struct stat st;
    if (stat(full, &st) != 0 || !S_ISREG(st.st_mode)) {
        write_all(cfd, "ERR not_found\n", 14);
        return;
    }
    int fd = open(full, O_RDONLY);
    if (fd < 0) {
        write_all(cfd, "ERR open_failed\n", 16);
        return;
    }
    char hdr[64];
    int hlen = snprintf(hdr, sizeof(hdr), "OK %lld\n", (long long)st.st_size);
    write_all(cfd, hdr, (size_t)hlen);
    static unsigned char buf[65536];
    ssize_t n;
    while ((n = read(fd, buf, sizeof(buf))) > 0) {
        if (write_all(cfd, buf, (size_t)n) != 0)
            break;
    }
    close(fd);
}

static void handle_lut_put(int cfd, FILE *fp, const char *args)
{
    char name[128] = {0};
    long long sz = 0;
    if (sscanf(args, "%127s %lld", name, &sz) < 2 || !is_safe_relpath(name) ||
        strchr(name, '/') != NULL || sz <= 0 || sz > MAX_LUT_BYTES) {
        write_all(cfd, "{\"error\":\"invalid_lut_args\"}\n", 29);
        return;
    }
    mkdir(LUT_DIR, 0755);
    char full[300];
    snprintf(full, sizeof(full), "%s/%s", LUT_DIR, name);
    int fd = open(full, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) {
        write_all(cfd, "{\"error\":\"create_failed\"}\n", 26);
        return;
    }
    unsigned char buf[4096];
    long long rem = sz;
    while (rem > 0) {
        size_t want = (rem > (long long)sizeof(buf)) ? sizeof(buf) : (size_t)rem;
        size_t got = fread(buf, 1, want, fp);
        if (got == 0) break;
        if (write_all(fd, buf, got) != 0) break;
        rem -= (long long)got;
    }
    close(fd);
    if (rem != 0) {
        unlink(full);
        write_all(cfd, "{\"error\":\"short_read\"}\n", 23);
        return;
    }
    snprintf(g_cam.active_lut, sizeof(g_cam.active_lut), "%s", name);
    char resp[384];
    int len = snprintf(resp, sizeof(resp),
                       "{\"ok\":true,\"lut\":\"%s\",\"size\":%lld,\"path\":\"%s\"}\n",
                       name, sz, full);
    write_all(cfd, resp, (size_t)len);
}

static void run_nas_sync_cmd(int cfd, const char *args)
{
    char url[256] = {0}, userpass[128] = {0};
    int n = sscanf(args, "%255s %127s", url, userpass);
    if (n < 1 || (strncmp(url, "http://", 7) != 0 && strncmp(url, "https://", 8) != 0)) {
        write_all(cfd, "{\"error\":\"usage: NAS_SYNC <http(s)://host:port/prefix> [user:pass]\"}\n", 69);
        return;
    }
    char cmd[640];
    if (n >= 2 && userpass[0]) {
        snprintf(cmd, sizeof(cmd),
                 "/usr/bin/s5m2x-nas-sync /mnt/sd1/DCIM '%s' --user '%s' --by-month 2>&1",
                 url, userpass);
    } else {
        snprintf(cmd, sizeof(cmd),
                 "/usr/bin/s5m2x-nas-sync /mnt/sd1/DCIM '%s' --by-month 2>&1",
                 url);
    }
    FILE *p = popen(cmd, "r");
    if (!p) {
        write_all(cfd, "{\"error\":\"popen_failed\"}\n", 25);
        return;
    }
    char out[256];
    while (fgets(out, sizeof(out), p) != NULL)
        write_all(cfd, out, strlen(out));
    pclose(p);
}

static void handle_tcp_client(int cfd)
{
    char line[512];
    static char resp[16384];
    FILE *fp = fdopen(cfd, "r");
    if (!fp) { close(cfd); return; }

    while (fgets(line, sizeof(line), fp) != NULL) {
        size_t n = strlen(line);
        while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r'))
            line[--n] = '\0';
        if (n == 0) continue;

        if (strcmp(line, "PING") == 0) {
            write_all(cfd, "PONG\n", 5);
        } else if (strcmp(line, "INFO") == 0) {
            build_discovery_json(resp, sizeof(resp));
            write_all(cfd, resp, strlen(resp));
        } else if (strcmp(line, "ICC_STATUS") == 0) {
            int icc_ok = file_exists("/dev/icc0");
            int icsm_ok = file_exists("/dev/icsm");
            int fd = open("/dev/icc0", O_RDWR);
            int open_ok = (fd >= 0);
            if (fd >= 0) close(fd);
            snprintf(resp, sizeof(resp), "{\"icc0\":%s,\"icsm\":%s,\"icc0_open\":%s}\n",
                     icc_ok ? "true" : "false", icsm_ok ? "true" : "false",
                     open_ok ? "true" : "false");
            write_all(cfd, resp, strlen(resp));
        } else if (strcmp(line, "CAM_PARAMS") == 0) {
            build_cam_params_json(resp, sizeof(resp));
            write_all(cfd, resp, strlen(resp));
        } else if (strcmp(line, "SD_LIST") == 0) {
            build_sd_list_json(resp, sizeof(resp));
            write_all(cfd, resp, strlen(resp));
        } else if (strncmp(line, "SD_GET ", 7) == 0) {
            handle_sd_get(cfd, line + 7);
        } else if (strcmp(line, "SHUTTER") == 0 || strncmp(line, "SHUTTER ", 8) == 0) {
            const char *act = (line[7] == ' ') ? (line + 8) : "press";
            int sent = send_icc_cmd(0x1001, act);
            if (strcmp(act, "press") == 0) g_cam.shutter_count++;
            snprintf(resp, sizeof(resp),
                     "{\"ok\":true,\"action\":\"%s\",\"iccSent\":%s,\"shutterCount\":%d}\n",
                     act, sent ? "true" : "false", g_cam.shutter_count);
            write_all(cfd, resp, strlen(resp));
        } else if (strncmp(line, "SET_PARAM ", 10) == 0) {
            char k[32] = {0}, v[64] = {0};
            if (sscanf(line + 10, "%31s %63s", k, v) == 2) {
                if (strcmp(k, "iso") == 0) snprintf(g_cam.iso, sizeof(g_cam.iso), "%s", v);
                else if (strcmp(k, "aperture") == 0) snprintf(g_cam.aperture, sizeof(g_cam.aperture), "%s", v);
                else if (strcmp(k, "shutter") == 0) snprintf(g_cam.shutter, sizeof(g_cam.shutter), "%s", v);
                else if (strcmp(k, "wb") == 0) snprintf(g_cam.wb, sizeof(g_cam.wb), "%s", v);
                else if (strcmp(k, "lut") == 0) snprintf(g_cam.active_lut, sizeof(g_cam.active_lut), "%s", v);
                char kv[100];
                snprintf(kv, sizeof(kv), "%s=%s", k, v);
                int sent = send_icc_cmd(0x1002, kv);
                snprintf(resp, sizeof(resp), "{\"ok\":true,\"key\":\"%s\",\"value\":\"%s\",\"iccSent\":%s}\n",
                         k, v, sent ? "true" : "false");
                write_all(cfd, resp, strlen(resp));
            } else {
                write_all(cfd, "{\"error\":\"usage: SET_PARAM <key> <value>\"}\n", 43);
            }
        } else if (strcmp(line, "LUT_LIST") == 0) {
            build_lut_list_json(resp, sizeof(resp));
            write_all(cfd, resp, strlen(resp));
        } else if (strncmp(line, "LUT_PUT ", 8) == 0) {
            handle_lut_put(cfd, fp, line + 8);
        } else if (strncmp(line, "NAS_SYNC ", 9) == 0) {
            run_nas_sync_cmd(cfd, line + 9);
        } else if (strcmp(line, "QUIT") == 0) {
            break;
        } else {
            write_all(cfd, "{\"error\":\"unknown_cmd\"}\n", 24);
        }
    }
    fclose(fp);
}

/* Lightweight Embedded HTTP REST & Media Server on TCP:8080 */
static void send_http_json(int cfd, int code, const char *body)
{
    char hdr[512];
    int hlen = snprintf(hdr, sizeof(hdr),
                        "HTTP/1.1 %d OK\r\n"
                        "Content-Type: application/json\r\n"
                        "Access-Control-Allow-Origin: *\r\n"
                        "Content-Length: %zu\r\n"
                        "Connection: close\r\n\r\n",
                        code, strlen(body));
    write_all(cfd, hdr, (size_t)hlen);
    write_all(cfd, body, strlen(body));
}

static void handle_http_client(int cfd)
{
    char req[1024];
    ssize_t n = read(cfd, req, sizeof(req) - 1);
    if (n <= 0) { close(cfd); return; }
    req[n] = '\0';

    char method[16] = {0}, path[512] = {0};
    sscanf(req, "%15s %511s", method, path);

    static char body[16384];
    if (strcmp(method, "OPTIONS") == 0) {
        const char *opt = "HTTP/1.1 204 No Content\r\nAccess-Control-Allow-Origin: *\r\n"
                          "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\nConnection: close\r\n\r\n";
        write_all(cfd, opt, strlen(opt));
    } else if (strcmp(path, "/api/info") == 0) {
        build_discovery_json(body, sizeof(body));
        send_http_json(cfd, 200, body);
    } else if (strcmp(path, "/api/params") == 0) {
        build_cam_params_json(body, sizeof(body));
        send_http_json(cfd, 200, body);
    } else if (strcmp(path, "/api/sd/list") == 0) {
        build_sd_list_json(body, sizeof(body));
        send_http_json(cfd, 200, body);
    } else if (strcmp(path, "/api/luts") == 0) {
        build_lut_list_json(body, sizeof(body));
        send_http_json(cfd, 200, body);
    } else if (strcmp(method, "POST") == 0 && strcmp(path, "/api/shutter") == 0) {
        int sent = send_icc_cmd(0x1001, "press");
        g_cam.shutter_count++;
        snprintf(body, sizeof(body),
                 "{\"ok\":true,\"action\":\"press\",\"iccSent\":%s,\"shutterCount\":%d}\n",
                 sent ? "true" : "false", g_cam.shutter_count);
        send_http_json(cfd, 200, body);
    } else if (strncmp(path, "/api/sd/file/", 13) == 0) {
        const char *rel = path + 13;
        if (!is_safe_relpath(rel)) {
            send_http_json(cfd, 400, "{\"error\":\"invalid_path\"}\n");
            close(cfd);
            return;
        }
        char full[560];
        struct stat st;
        snprintf(full, sizeof(full), "/mnt/sd1/%s", rel);
        if (stat(full, &st) != 0 || !S_ISREG(st.st_mode)) {
            send_http_json(cfd, 404, "{\"error\":\"not_found\"}\n");
            close(cfd);
            return;
        }
        int fd = open(full, O_RDONLY);
        if (fd < 0) {
            send_http_json(cfd, 500, "{\"error\":\"open_failed\"}\n");
            close(cfd);
            return;
        }
        const char *ctype = "application/octet-stream";
        if (strstr(rel, ".JPG") || strstr(rel, ".jpg") || strstr(rel, ".JPEG"))
            ctype = "image/jpeg";
        char hdr[512];
        int hlen = snprintf(hdr, sizeof(hdr),
                            "HTTP/1.1 200 OK\r\n"
                            "Content-Type: %s\r\n"
                            "Access-Control-Allow-Origin: *\r\n"
                            "Content-Length: %lld\r\n"
                            "Connection: close\r\n\r\n",
                            ctype, (long long)st.st_size);
        write_all(cfd, hdr, (size_t)hlen);
        static unsigned char fbuf[65536];
        ssize_t rn;
        while ((rn = read(fd, fbuf, sizeof(fbuf))) > 0) {
            if (write_all(cfd, fbuf, (size_t)rn) != 0) break;
        }
        close(fd);
    } else {
        send_http_json(cfd, 404, "{\"error\":\"not_found\"}\n");
    }
    close(cfd);
}

static int bind_tcp(int port)
{
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return -1;
    int opt = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = INADDR_ANY;
    addr.sin_port = htons((uint16_t)port);
    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0 || listen(fd, 8) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}

int main(void)
{
    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);
    signal(SIGPIPE, SIG_IGN);

    int ufd = socket(AF_INET, SOCK_DGRAM, 0);
    int opt = 1;
    setsockopt(ufd, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));
    setsockopt(ufd, SOL_SOCKET, SO_BROADCAST, &opt, sizeof(opt));
    struct sockaddr_in uaddr;
    memset(&uaddr, 0, sizeof(uaddr));
    uaddr.sin_family = AF_INET;
    uaddr.sin_addr.s_addr = INADDR_ANY;
    uaddr.sin_port = htons(DSOFTBUS_COAP_PORT);
    if (bind(ufd, (struct sockaddr *)&uaddr, sizeof(uaddr)) < 0) {
        perror("bind udp");
        return 1;
    }

    int tfd = bind_tcp(DSOFTBUS_SESSION_PORT);
    int hfd = bind_tcp(HTTP_API_PORT);
    if (tfd < 0 || hfd < 0) {
        perror("bind tcp");
        return 1;
    }

    printf("[OK] oh_dsoftbus_lite listening (UDP:%d CoAP, TCP:%d Control, HTTP:%d REST/Media)\n",
           DSOFTBUS_COAP_PORT, DSOFTBUS_SESSION_PORT, HTTP_API_PORT);
    fflush(stdout);

    while (g_running) {
        fd_set rfds;
        int maxfd = ufd;
        if (tfd > maxfd) maxfd = tfd;
        if (hfd > maxfd) maxfd = hfd;
        struct timeval tv = { .tv_sec = 2, .tv_usec = 0 };

        FD_ZERO(&rfds);
        FD_SET(ufd, &rfds);
        FD_SET(tfd, &rfds);
        FD_SET(hfd, &rfds);

        if (select(maxfd + 1, &rfds, NULL, NULL, &tv) <= 0)
            continue;

        if (FD_ISSET(ufd, &rfds)) {
            char buf[512], resp[512];
            struct sockaddr_in peer;
            socklen_t plen = sizeof(peer);
            if (recvfrom(ufd, buf, sizeof(buf) - 1, 0, (struct sockaddr *)&peer, &plen) > 0) {
                build_discovery_json(resp, sizeof(resp));
                (void)sendto(ufd, resp, strlen(resp), 0, (struct sockaddr *)&peer, plen);
            }
        }
        if (FD_ISSET(tfd, &rfds)) {
            int cfd = accept(tfd, NULL, NULL);
            if (cfd >= 0) handle_tcp_client(cfd);
        }
        if (FD_ISSET(hfd, &rfds)) {
            int cfd = accept(hfd, NULL, NULL);
            if (cfd >= 0) handle_http_client(cfd);
        }
    }

    close(ufd);
    close(tfd);
    close(hfd);
    return 0;
}
