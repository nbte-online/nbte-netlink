/* Exercise wire formats independently of the QNX transport. */
#include "nl_frames.h"
#include <assert.h>

static void test_arp(void) {
    Lease us = {.mac = {2,3,4,5,6,7}, .ip = {172,20,10,2}, .gw = {172,20,10,1}};
    Lease peer = {.mac = {4,3,4,5,6,7}, .ip = {172,20,10,1}};
    uint8_t raw[1516] = {0,1}, *f = raw + 2, learned[6] = {0};
    const uint8_t *frame = 0;
    assert(!unwrap(raw, 0, &frame) && !unwrap(raw, 4, &frame) && !unwrap(raw, 1517, &frame));
    assert(arp_build(f, &us, 0, us.gw) == 42);
    assert(unwrap(raw, 44, &frame) == 42 && frame == f);
    assert(eth_type(f, 42) == 0x806 && f[0] == 255 && !memcmp(f + 6, us.mac, 6));
    assert(!arp_parse(f, 41, &peer, learned));
    assert(arp_parse(f, 42, &peer, learned) == 1);
    assert(arp_build(f, &peer, us.mac, us.ip) == 42);
    assert(arp_parse(f, 42, &us, learned) == 2 && !memcmp(learned, peer.mac, 6));
    f[41]++;
    assert(!arp_parse(f, 42, &us, learned));
}

static void test_dhcp(void) {
    Lease l = {.mac = {2,3,4,5,6,7}, .xid = {7,8,9,10}};
    uint8_t f[1514], *boot = f + 42, *opt = boot + 240;
    assert(ip_sum((const uint8_t *)"abc", 3, 0) == 0x3b9d);
    assert(dhcp_build(f, &l, 0) == 342 && opt[0] == 53 && opt[2] == 1);
    assert(eth_type(f, 342) == 0x800 && !ip_sum(f + 14, 20, 0) && !udp_sum(f + 14, 308));
    const uint8_t reply[] = {53,1,2,54,4,172,20,10,1,1,4,255,255,255,240,3,4,172,20,10,1,
                             6,4,8,8,8,8,51,4,0,0,1,44,50,4,172,20,10,2,255};
    f[35] = 67;
    f[37] = 68;
    f[40] = f[41] = 0;
    boot[0] = 2;
    memcpy(boot + 16, reply + 35, 4);
    memcpy(opt, reply, sizeof reply);
    assert(!dhcp_parse(f, 341, &l, 2));
    boot[4]++;
    assert(!dhcp_parse(f, 342, &l, 2));
    boot[4]--;
    assert(dhcp_parse(f, 342, &l, 2));
    assert(l.mask[3] == 240 && l.dns[0] == 8 && l.seconds == 300 && l.gw[3] == 1 && l.requested[3] == 2);
    uint8_t request[1514];
    assert(dhcp_build(request, &l, 1) == 342 && request[284] == 3);
    assert(request[285] == 50 && !memcmp(request + 287, l.ip, 4));
    assert(request[291] == 54 && !memcmp(request + 293, l.server, 4));
    opt[2] = 5;
    opt[8]++;
    assert(!dhcp_parse(f, 342, &l, 5));
    opt[8]--;
    assert(dhcp_parse(f, 342, &l, 5));
    opt[4] = 255;
    assert(!dhcp_parse(f, 342, &l, 5));
}

int main(void) {
    test_arp();
    test_dhcp();
    return 0;
}
