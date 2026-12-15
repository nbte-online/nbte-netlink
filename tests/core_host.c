/* core_host.c - command-line access to nl_core.c for the Python tests (host build only).
 *   dns-build NAME ID          -> hex of the query
 *   dns-parse HEX ID           -> "1 1.2.3.4" | "0" | "-1" | "-2"
 *   json-fixed FILE PATH DEC   -> value or "none"
 *   json-str FILE PATH         -> value or "none"
 *   http FILE                  -> "status date_hhmm body_len\n<body>"
 *   nmea LINE | latlon TEXT    -> "lat_e4 lon_e4" or "none"
 *   wmo CODE | hhmm GMT OFFSET | fixed V DEC | ipv4 TEXT | wttr TEXT
 *   wifi FILE                  -> "found|ssid|pass"
 *   screen key=value...        -> screen text from an NlState
 */
#include "nl_core.h"
#include <arpa/inet.h>

static char *slurp(const char *path, int *n) {
    static char buf[65536];
    FILE *f = fopen(path, "rb");
    if (!f) { *n = 0; buf[0] = 0; return buf; }
    *n = (int)fread(buf, 1, sizeof buf - 1, f);
    fclose(f);
    buf[*n] = 0;
    return buf;
}

int main(int argc, char **argv) {
    if (argc < 2) return 64;
    const char *c = argv[1];
    if (!strcmp(c, "dns-build") && argc == 4) {
        uint8_t b[512];
        int n = nl_dns_build(b, sizeof b, (uint16_t)strtol(argv[3], 0, 0), argv[2]);
        if (n < 0) { printf("-1\n"); return 0; }
        for (int i = 0; i < n; i++) printf("%02x", b[i]);
        printf("\n");
        return 0;
    }
    if (!strcmp(c, "dns-parse") && argc == 4) {
        uint8_t b[1024];
        int n = 0;
        for (const char *h = argv[2]; h[0] && h[1] && n < (int)sizeof b; h += 2) {
            unsigned v;
            sscanf(h, "%2x", &v);
            b[n++] = (uint8_t)v;
        }
        uint32_t a = 0;
        int r = nl_dns_parse_a(b, n, (uint16_t)strtol(argv[3], 0, 0), &a);
        if (r == 1) { struct in_addr ia; ia.s_addr = a; printf("1 %s\n", inet_ntoa(ia)); }
        else printf("%d\n", r);
        return 0;
    }
    if (!strcmp(c, "json-fixed") && argc == 5) {
        int n;
        long v;
        char *j = slurp(argv[2], &n);
        if (nl_json_fixed(j, argv[3], atoi(argv[4]), &v)) printf("%ld\n", v); else printf("none\n");
        return 0;
    }
    if (!strcmp(c, "json-str") && argc == 4) {
        int n;
        char out[256];
        char *j = slurp(argv[2], &n);
        if (nl_json_str(j, argv[3], out, sizeof out)) printf("%s\n", out); else printf("none\n");
        return 0;
    }
    if (!strcmp(c, "http") && argc == 3) {
        int n;
        NlHttp h;
        char *r = slurp(argv[2], &n);
        int ok = nl_http_parse(r, n, &h);
        printf("%d %d %s %d\n%s", ok, h.status, h.date_hhmm[0] ? h.date_hhmm : "-", h.body_len, h.body ? h.body : "");
        return 0;
    }
    if ((!strcmp(c, "nmea") || !strcmp(c, "latlon")) && argc == 3) {
        long a, b;
        int ok = c[0] == 'n' ? nl_nmea_parse(argv[2], &a, &b) : nl_latlon_parse(argv[2], &a, &b);
        if (ok) printf("%ld %ld\n", a, b); else printf("none\n");
        return 0;
    }
    if (!strcmp(c, "wmo") && argc == 3) { printf("%s\n", nl_wmo_text(atoi(argv[2]))); return 0; }
    if (!strcmp(c, "hhmm") && argc == 4) { char o[6]; nl_local_hhmm(argv[2], atol(argv[3]), o); printf("%s\n", o); return 0; }
    if (!strcmp(c, "fixed") && argc == 4) { char o[32]; nl_fmt_fixed(o, sizeof o, atol(argv[2]), atoi(argv[3])); printf("%s\n", o); return 0; }
    if (!strcmp(c, "ipv4") && argc == 3) {
        uint32_t a;
        unsigned p;
        if (nl_ipv4_parse(argv[2], &a, &p)) { struct in_addr ia; ia.s_addr = a; printf("%s %u\n", inet_ntoa(ia), p); }
        else printf("none\n");
        return 0;
    }
    if (!strcmp(c, "wttr") && argc == 3) {
        long t;
        int h;
        char cond[40];
        if (nl_wttr_parse(argv[2], &t, cond, sizeof cond, &h)) printf("%ld|%s|%d\n", t, cond, h); else printf("none\n");
        return 0;
    }
    if (!strcmp(c, "wifi") && argc == 3) {
        int n;
        char ssid[40], pass[72];
        char *t = slurp(argv[2], &n);
        int f = nl_wifi_parse(t, ssid, sizeof ssid, pass, sizeof pass);
        printf("%d|%s|%s\n", f, ssid, pass);
        return 0;
    }
    if (!strcmp(c, "screen")) {
        NlState s;
        nl_state_init(&s);
        for (int i = 2; i < argc; i++) {
            char k[32], *v = strchr(argv[i], '=');
            if (!v) return 64;
            snprintf(k, sizeof k, "%.*s", (int)(v - argv[i]), argv[i]);
            v++;
#define S_(name) else if (!strcmp(k, #name)) snprintf(s.name, sizeof s.name, "%s", v)
#define L_(name) else if (!strcmp(k, #name)) s.name = atol(v)
            if (0) {}
            S_(fail); S_(stack); S_(local_ip); S_(public_ip); S_(dns); S_(loc_src); S_(loc_name); S_(wx_src); S_(cond);
            S_(updated); S_(wx_fail); S_(wifi_ssid); S_(wifi_pass); S_(wifi_src);
            L_(phase); L_(online); L_(dns_ms); L_(tcp_ms); L_(have_loc); L_(lat_e4); L_(lon_e4); L_(have_wx);
            L_(temp_e1); L_(wind_e1); L_(humidity); L_(next_s); L_(gave_up); L_(wifi_looked);
            else return 64;
        }
        char out[2048];
        nl_screen(&s, out, sizeof out);
        printf("%s", out);
        return 0;
    }
    return 64;
}
