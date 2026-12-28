/* emu_radio.c - a pretended Wi-Fi radio for the emulator, which has none (LD_PRELOAD for the unit's own
 * wpa_supplicant). It answers the driver calls: a search finds the networks below, the open one must not reach
 * NetLink's list. It lets nobody in: there is no access point behind it, so joining ends with NetLink's "does not let
 * us in". Emulator only, never in a package. Built and installed by walk_lab.py. */
#include "qnxmini.h"
typedef struct { unsigned char *p; unsigned n; } Part;
extern int MsgSendvnc_r(int c, const Part *s, int sn, const Part *r, int rn);

static const char *const g_names[] = {"Open cafe", "iPhone (\xd0\x90\xd0\xbd\xd0\xbd\xd0\xb0)", "Home WiFi", "Garage",
                                      "Neighbour 5", "Office", "Far away"};
static const signed char g_levels[] = {-50, -42, -61, -66, -71, -77, -84};
enum { NETWORKS = sizeof g_levels, OPEN_ONE = 0 };
static const unsigned char g_rsn[] = {0x30, 0x14, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 1,
                                     0, 0, 0x0f, 0xac, 2, 0, 0};

static unsigned char *put(unsigned char *p, unsigned cmd, const void *d, unsigned n) {
    unsigned len = 4 + n; memset(p, 0, len);
    p[0] = len; p[1] = len >> 8; p[2] = cmd; p[3] = cmd >> 8; memcpy(p + 4, d, n); return p + len;
}
static unsigned char *point(unsigned char *p, unsigned cmd, const void *d, unsigned n, unsigned flags) {
    unsigned char b[80]; b[0] = n; b[1] = 0; b[2] = flags; b[3] = 0; memcpy(b + 4, d, n); return put(p, cmd, b, n + 4);
}
static unsigned found(unsigned char *out, unsigned cap) {
    unsigned char *p = out;
    if (cap < 900) return 0;
    for (unsigned i = 0; i < NETWORKS; i++) {
        unsigned char ap[16] = {1, 0, 2, 0, 0, 0, 0, (unsigned char)(i + 1)};
        unsigned char freq[8] = {(unsigned char)(1 + 5 * (i % 3)), 0, 0, 0, 0, 0, 0, 0};
        unsigned char qual[4] = {60, (unsigned char)g_levels[i], (unsigned char)-95, 15};
        p = put(p, 0x8b15, ap, 16);
        p = point(p, 0x8b1b, g_names[i], strlen(g_names[i]), 1);
        p = put(p, 0x8b05, freq, 8);
        p = put(p, 0x8c01, qual, 4);
        if (i != OPEN_ONE) p = point(p, 0x8c05, g_rsn, sizeof g_rsn, 0);
    }
    return (unsigned)(p - out);
}
extern int dup2(int a, int b); extern unsigned if_nametoindex(const char *name);
/* "the search is done": the driver says it on the routing socket, which the program opens right after the first one */
static void done(int sock, const char *name) {
    static int out = -1;
    if (out < 0) { int p[2]; if (pipe(p)) return; dup2(p[0], sock + 1); out = p[1]; }
    unsigned char m[24]; memset(m, 0, sizeof m); unsigned i = if_nametoindex(name);
    m[0] = sizeof m; m[2] = 3; m[3] = 0x11; m[4] = i; m[5] = i >> 8; m[0x16] = 0x69;
    write(out, m, sizeof m);
}
int MsgSendv_r(int c, const Part *s, int sn, const Part *r, int rn) {
    if (sn < 3 || s[0].n != 16 || s[1].n != 28 || s[0].p[5] != 0x69) return MsgSendvnc_r(c, s, sn, r, rn);
    unsigned what = s[1].p[16] | s[1].p[17] << 8;
    if (rn > 1 && r[1].n == s[1].n) memcpy(r[1].p, s[1].p, s[1].n);
    if (rn > 2 && r[2].n == s[2].n) memcpy(r[2].p, s[2].p, s[2].n);
    unsigned got = 0;
    if (what == 0x8b18) done(c, (const char *)s[1].p);
    if (rn > 3 && what == 0x8b0b && r[3].n >= 568) {
        unsigned char *g = r[3].p; memset(g, 0, r[3].n);
        g[15] = 1; g[280] = 22; g[281] = 22; g[564] = 0xf; got = 568;
    } else if (rn > 3 && what == 0x8b19) got = found(r[3].p, r[3].n);
    if (rn > 2 && got) { r[2].p[20] = got; r[2].p[21] = got >> 8; }
    return 0;
}
