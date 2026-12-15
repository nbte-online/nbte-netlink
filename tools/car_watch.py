#!/usr/bin/env python3
"""Watch NetLink on the head unit live, read-only: Setup screen, new log lines, ESP32 status, the helper processes.

    installer/.venv/bin/python -I apps/netlink/tools/car_watch.py            # filtered log (no wifi:/dns: noise)
    installer/.venv/bin/python -I apps/netlink/tools/car_watch.py --all      # every log line

Ctrl-C stops. Changes nothing on the car.
"""
import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, "installer"))
import nbt_apps  # noqa: E402
import nbt_web  # noqa: E402

ST = "/dev/shmem/netlink"
NOISE = ("wifi:", "  dns:", "weather")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=nbt_web.ENET_HOST)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--every", type=float, default=3)
    a = ap.parse_args()
    s = nbt_apps.SshBootstrap(a.host, nbt_web.DEFAULT_USER, nbt_web.DEFAULT_PASS, 22, log=lambda t: None)
    s.connect()
    seen, last_screen, last_procs, last_esp = 0, "", "", ""
    try:
        while True:
            try:
                o = s.run("cat %s/setup.txt; echo '@@'; cat %s/netlink.log; echo '@@'; "
                          "pidin arg | grep -e devc-serusb -e 'prefix=/nbte' -e netlink-qnx | grep -v grep; echo '@@'; "
                          "cat %s/esp-status 2>/dev/null" % (ST, ST, ST), timeout=20)[1]
            except Exception as e:  # noqa: BLE001
                print("(ssh: %s, reconnecting)" % e, flush=True)
                time.sleep(3)
                s.connect()
                continue
            screen, log, procs, esp = (o.split("@@\n") + ["", "", "", ""])[:4]
            t = time.strftime("%H:%M:%S")
            if screen != last_screen:
                print("\n[%s] SETUP:\n  " % t + "\n  ".join(l for l in screen.splitlines() if l.strip()), flush=True)
                last_screen = screen
            if procs != last_procs:
                print("[%s] PROCS:\n  " % t + "\n  ".join(l.strip() for l in procs.splitlines() if l.strip()), flush=True)
                last_procs = procs
            lines = log.splitlines()
            if len(lines) < seen:
                seen = 0
            for l in lines[seen:]:
                if a.all or not l.startswith(NOISE):
                    print("[%s] %s" % (t, l), flush=True)
            seen = len(lines)
            if esp.strip() and esp != last_esp:
                print("[%s] ESP32: %s" % (t, esp.strip()[:300]), flush=True)
                last_esp = esp
            time.sleep(a.every)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
