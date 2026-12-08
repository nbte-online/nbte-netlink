#!/usr/bin/env python3
"""screen_review - show the NetLink "Internet" screen in the emulator for a set of daemon states, on one picture.

Emulator only. Every case is an NlState; the screen text is made by the daemon's own formatter (src/nl_core.c, host
build), written to /dev/shmem/netlink/screen.txt in the guest, and the app is asked to open its screen
(nbte_dev.hpp). The daemon is on hold meanwhile, so it does not replace the text.

  screen_review.py                 the sheet in work/netlink-screen.png
  screen_review.py --out FILE.png
  screen_review.py --check GOLDEN.png   compare with an earlier sheet; exit status 1 and the new one in work/
"""
import os
import subprocess
import sys

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(APP))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor"))

from nbte.emu import screens                                                # noqa: E402

STATE = "/dev/shmem/netlink"
ONLINE = ["phase=2", "online=1", "stack=/idrive", "local_ip=160.48.199.225", "dns=160.48.199.3 (udp)", "dns_ms=12",
          "tcp_ms=40", "have_loc=1", "loc_src=IP", "loc_name=Kyiv, Ukraine", "lat_e4=504501", "lon_e4=305234",
          "public_ip=203.0.113.7", "have_wx=1", "temp_e1=-54", "cond=Overcast", "wind_e1=72", "humidity=93",
          "updated=04:47", "wx_src=open-meteo", "next_s=300"]
WIDEST = ["phase=2", "online=1", "stack=/idrive", "local_ip=255.255.255.255", "dns=255.255.255.255 (udp)",
          "dns_ms=9999", "tcp_ms=9999", "have_loc=1", "loc_src=manual", "lat_e4=-899999", "lon_e4=-1799999",
          "loc_name=Llanfairpwllgwyngyll, United Kingdom", "public_ip=255.255.255.255", "have_wx=1", "temp_e1=-999",
          "cond=Thunderstorm with heavy hail", "wind_e1=1999", "humidity=100", "updated=23:59",
          "wx_src=wttr.in, GMT", "next_s=5940", "wifi_looked=3", "wifi_ssid=" + "W" * 32, "wifi_pass=" + "m" * 63]
CASES = [
    ("not checked yet", []),
    ("online, car Wi-Fi found", ONLINE + ["wifi_looked=3", "wifi_ssid=MyBMW 1234", "wifi_pass=s3cret-pass"]),
    ("widest values", WIDEST),
    ("offline", ["phase=2", "fail=no route (stacks default)", "wifi_looked=13", "next_s=45"]),
]
def screen_text(args):
    done = subprocess.run([os.path.join(APP, "build", "core_host"), "screen", *args], capture_output=True, text=True,
                          check=True)
    return done.stdout


def pages(name, text):
    """Every state is reviewed on the app's three screens."""
    yield name, text
    yield name + ", network", text, "open-network"
    yield name + ", location and weather", text, "open-location"


def main(argv):
    subprocess.run([os.path.join(APP, "build.sh"), "--host-only"], check=True, stdout=subprocess.DEVNULL)
    texts = [page for name, args in CASES for page in pages(name, screen_text(args))]
    screens.text_review_main(argv, STATE, texts, "netlink-screen", os.path.join(ROOT, "work"))


if __name__ == "__main__":
    main(sys.argv[1:])
