/* setup_host.c - command-line access to nl_setup.c for the Python tests (host build only).
 *   plan PATH [confirmed] [fact=value ...]  -> "action N confirm N current N user N" line, then the setup screen
 *        facts: pan, coding_error, written, hotspot, usb, stack, joined, iface, ip, told, firewall, online, checked, backup
 *   coding FILE NAME          -> "<1|0|-1> <raw value>"
 *   coding-on FILE NAME       -> the value that switches NAME on, or "none"
 *   ifconfig FILE PREFIX [SKIP] -> "<name> <ip>" or "none"
 *   usb FILE [BUS:DEV ...]     -> "<bus> <dev>" or "none" (the given devices are busy)
 *   busy FILE                 -> the busy USB devices in pidin output, "bus:dev" each
 *   pids FILE WORD1 [WORD2]   -> the pids of matching pidin lines
 *   pf FILE IFACE             -> 1 / 0
 *   pf-rules FILE             -> the rule lines
 *   form TEXT                 -> the urlencoded value or "-1"
 *   on-from-off RAW           -> the on value or "none"
 *   wpa SSID PSK              -> the config or "-1"
 */
#include "qnxmini.h"
#include "nl_setup.h"

static char *slurp(const char *path) {
    static char buf[65536];
    FILE *f = fopen(path, "rb");
    size_t n = f ? fread(buf, 1, sizeof buf - 1, f) : 0;
    if (f) fclose(f);
    buf[n] = 0;
    return buf;
}

static void set_fact(NlFacts *f, const char *k, const char *v) {
    int n = atoi(v);
    if (!strcmp(k, "pan")) f->coded = n;
    else if (!strcmp(k, "stick")) f->stick = nl_stick_word(v);
    else if (!strcmp(k, "coding_error")) f->coding_error = n;
    else if (!strcmp(k, "unsure")) f->coding_unsure = n;
    else if (!strcmp(k, "undone")) f->coding_undone = n;
    else if (!strcmp(k, "wait")) f->coding_wait = n;
    else if (!strcmp(k, "lost")) f->coding_lost = n;
    else if (!strcmp(k, "written")) f->coding_written = n;
    else if (!strcmp(k, "hotspot")) f->hotspot_known = n;
    else if (!strcmp(k, "variant")) f->usb_variant = n;
    else if (!strcmp(k, "failed")) f->usb_failed = n;
    else if (!strcmp(k, "hold")) f->usb_hold = n;
    else if (!strcmp(k, "usb")) f->usb_found = n;
    else if (!strcmp(k, "stack")) f->usb_stack = n;
    else if (!strcmp(k, "joined")) f->joined = n;
    else if (!strcmp(k, "unsure")) f->join_unsure = n;
    else if (!strcmp(k, "iface")) snprintf(f->iface, sizeof f->iface, "%s", v);
    else if (!strcmp(k, "ip")) snprintf(f->iface_ip, sizeof f->iface_ip, "%s", v);
    else if (!strcmp(k, "told")) f->esp_told = n;
    else if (!strcmp(k, "firewall")) f->firewall_open = n;
    else if (!strcmp(k, "online")) f->online = n;
    else if (!strcmp(k, "checked")) f->checked = n;
    else if (!strcmp(k, "backup")) f->coding_backup = n;
    else fprintf(stderr, "unknown fact %s\n", k);
}

int main(int argc, char **argv) {
    if (argc < 2) return 64;
    const char *c = argv[1];
    if (!strcmp(c, "lte") && argc == 4) {
        char out[128];
        nl_lte_line(argv[2], argv[3], out, sizeof out);
        puts(out);
        return 0;
    }
    if (!strcmp(c, "plan") && argc >= 3) {
        NlFacts f;
        NlPlan p;
        int confirmed = 0;
        char screen[1024];
        nl_facts_init(&f);
        for (int i = 3; i < argc; i++) {
            char *eq = strchr(argv[i], '=');
            if (!eq) { confirmed = !strcmp(argv[i], "confirmed"); continue; }
            *eq = 0;
            set_fact(&f, argv[i], eq + 1);
        }
        int path = nl_path_parse(argv[2]);
        nl_setup_plan(path, &f, confirmed, &p);
        nl_setup_screen(path, &p, f.coding_backup, "status", screen, sizeof screen);
        printf("action %d confirm %d current %d user %d\n%s", p.action, p.needs_confirm, p.current, p.user, screen);
        return 0;
    }
    if (!strcmp(c, "coding") && argc == 4) {
        char raw[128];
        int v = nl_coding_value(slurp(argv[2]), argv[3], raw, sizeof raw);
        printf("%d %s\n", v, raw);
        return 0;
    }
    if (!strcmp(c, "coding-ready") && argc == 3) return printf("%d\n", nl_coding_ready(slurp(argv[2]))) < 0;
    if (!strcmp(c, "coding-stored") && argc == 5) {
        const char *text = slurp(argv[2]);
        printf("%d %d %d\n", nl_coding_stored(text, atoi(argv[3]), atoi(argv[4])), nl_coding_pending_id(text),
               nl_coding_stored_id(text));
        return 0;
    }
    if (!strcmp(c, "coding-group") && argc == 4) {
        char g[64];
        printf("%s\n", nl_coding_group(slurp(argv[2]), argv[3], g, sizeof g) ? g : "none");
        return 0;
    }
    if (!strcmp(c, "coding-on") && argc == 4) {
        char out[64];
        printf("%s\n", nl_coding_on_value(slurp(argv[2]), argv[3], out, sizeof out) ? out : "none");
        return 0;
    }
    if (!strcmp(c, "ifconfig") && argc >= 4) {
        char name[16], ip[16];
        if (nl_ifconfig_find(slurp(argv[2]), argv[3], argc > 4 ? argv[4] : 0, name, sizeof name, ip, sizeof ip))
            printf("%s %s\n", name, ip[0] ? ip : "-");
        else
            printf("none\n");
        return 0;
    }
    if (!strcmp(c, "iphone") && argc >= 3) {
        char classes[512];
        int pid = nl_usb_iphone(slurp(argv[2]), classes, sizeof classes);
        printf("%04x %s\n", pid, classes);
        return 0;
    }
    if (!strcmp(c, "usb") && argc >= 3) {
        int busy[8], n = 0, bus, dev;
        for (int i = 3; i < argc && n < 8; i++) busy[n++] = NL_USB_ID(atoi(argv[i]), atoi(strchr(argv[i], ':') + 1));
        if (nl_usb_find_net(slurp(argv[2]), busy, n, &bus, &dev)) printf("%d %d\n", bus, dev);
        else printf("none\n");
        return 0;
    }
    if (!strcmp(c, "usblist") && argc == 3) {
        char list[240];
        nl_usb_list(slurp(argv[2]), list, sizeof list);
        printf("%s\n", list);
        return 0;
    }
    if (!strcmp(c, "lteplug") && argc == 3) {
        printf("%d\n", nl_usb_lte_plugged(slurp(argv[2])));
        return 0;
    }
    if (!strcmp(c, "serial") && argc == 3) {
        int v, d;
        if (nl_usb_find_serial(slurp(argv[2]), &v, &d)) printf("%04x %04x\n", v, d);
        else printf("none\n");
        return 0;
    }
    if (!strcmp(c, "stick") && argc == 3) {
        int v = 0, d = 0;
        if (nl_usb_find_stick(slurp(argv[2]), &v, &d)) printf("%04x %04x\n", v, d);
        else printf("none\n");
        return 0;
    }
    if (!strcmp(c, "lease") && argc == 3) {         /* the text itself, not a file */
        char ip[16], gateway[16], mask[16];
        if (nl_stick_lease(argv[2], ip, gateway, mask)) printf("%s/%s/%s\n", ip, gateway, mask);
        else printf("none\n");
        return 0;
    }
    if (!strcmp(c, "slip") && argc == 4) {          /* slip KIND HEX -> encoded hex, then decoded kind + hex */
        unsigned char in[NL_SLIP_MAX], out[2 * NL_SLIP_MAX + 4];
        int n = 0;
        for (const char *h = argv[3]; h[0] && h[1] && n < NL_SLIP_MAX; h += 2) {
            char b[3] = {h[0], h[1], 0};
            in[n++] = (unsigned char)strtol(b, 0, 16);
        }
        int k = nl_slip_encode(argv[2][0], in, n, out, (int)sizeof out);
        for (int i = 0; i < k; i++) printf("%02x", out[i]);
        printf("\n");
        NlSlip s;
        memset(&s, 0, sizeof s);
        for (int i = 0; i < k; i++) {
            int len = nl_slip_feed(&s, out[i]);
            if (len <= 0) continue;
            printf("%c ", s.buf[0]);
            for (int j = 1; j < len; j++) printf("%02x", s.buf[j]);
            printf("\n");
        }
        return 0;
    }
    if (!strcmp(c, "whole") && argc == 3) {          /* whole HEX -> 1 an intact IPv4 packet, 0 a damaged one */
        unsigned char in[NL_SLIP_MAX];
        int n = 0;
        for (const char *h = argv[2]; h[0] && h[1] && n < NL_SLIP_MAX; h += 2) {
            char b[3] = {h[0], h[1], 0};
            in[n++] = (unsigned char)strtol(b, 0, 16);
        }
        printf("%d\n", nl_packet_whole(in, n));
        return 0;
    }
    if (!strcmp(c, "reply") && argc == 3) {          /* reply TEXT -> "ok|bad <file> <text>" */
        char t[512];
        snprintf(t, sizeof t, "%s", argv[2]);
        int ok = nl_esp_reply_check(t);
        printf("%s %s %s\n", ok ? "ok" : "bad", nl_esp_reply_file(t), t);
        return 0;
    }
    if (!strcmp(c, "busy") && argc == 3) {
        int busy[8], n = nl_pidin_usb_busy(slurp(argv[2]), busy, 8);
        for (int i = 0; i < n; i++) printf("%d:%d\n", busy[i] / 256, busy[i] % 256);
        return 0;
    }
    if (!strcmp(c, "pids") && argc >= 4) {
        int pids[8], n = nl_pidin_find(slurp(argv[2]), argv[3], argc > 4 ? argv[4] : 0, pids, 8);
        for (int i = 0; i < n; i++) printf("%d\n", pids[i]);
        return 0;
    }
    if (!strcmp(c, "pf") && argc == 4) {
        printf("%d\n", nl_pf_has_pass(slurp(argv[2]), argv[3]));
        return 0;
    }
    if (!strcmp(c, "pf-rules") && argc == 3) {
        static char out[16384];
        nl_pf_rules_only(slurp(argv[2]), out, sizeof out);
        printf("%s", out);
        return 0;
    }
    if (!strcmp(c, "form") && argc == 3) {
        char out[64];
        if (nl_form_encode(argv[2], out, sizeof out) < 0) printf("-1\n");
        else printf("%s\n", out);
        return 0;
    }
    if (!strcmp(c, "speller") && argc == 3) {                   /* hex bytes of the Parcel */
        unsigned char p[256];
        unsigned n = 0;
        for (const char *h = argv[2]; h[0] && h[1] && n < sizeof p; h += 2) {
            unsigned v;
            if (sscanf(h, "%2x", &v) != 1) break;
            p[n++] = (unsigned char)v;
        }
        char out[16];
        if (nl_speller_text(p, n, out, sizeof out) < 0) printf("-1\n");
        else printf("%s\n", out);
        return 0;
    }
    if (!strcmp(c, "scan") && argc == 3) {                      /* one name per line */
        char names[NL_SCAN_MAX][NL_SSID_BYTES];
        int n = nl_scan_names(argv[2], names, NL_SCAN_MAX);
        for (int i = 0; i < n; i++) printf("%s\n", names[i]);
        return 0;
    }
    if (!strcmp(c, "on-from-off") && argc == 3) {
        char out[64];
        printf("%s\n", nl_coding_on_from_off(argv[2], out, sizeof out) ? out : "none");
        return 0;
    }
    if (!strcmp(c, "hotspot-ok") && argc == 4) {
        printf("%d\n", nl_hotspot_ok(argv[2], argv[3]));
        return 0;
    }
    return 64;
}
