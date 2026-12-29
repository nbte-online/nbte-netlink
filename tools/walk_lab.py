#!/usr/bin/env python3
"""walk_lab.py - what tools/press_check.py needs in the emulator to walk NetLink's Wi-Fi path.

  walk_lab.py setup     coding stand-in, the unit's own wpa_supplicant and a pretended radio; NetLink forgets its path
  walk_lab.py remove    everything of it out again, NetLink as installed

The emulator has no Wi-Fi and no coding backend. The coding shell is emu-coding.sh. wpa_supplicant is the unit's own
program from the firmware the emulator runs (it stays on this machine, never in the repository), on tap0 instead of
wcl0, with emu_radio.c instead of the radio driver.
"""
import glob
import os
import subprocess
import sys
import tempfile

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(APP, "vendor"))
from nbte.emu import guest  # noqa: E402

PLUGIN = "/var/opt/hmi/data/ID5/Plugins/NetLink"
FIRMWARE = os.path.expanduser("~/.cache/idrive6/firmware/.generations/*/firmware/rootfs/opt/conn/bin/wpa_supplicant")
WPA, RADIO, WRAPPER = "/dev/shmem/lab-wpa", "/dev/shmem/lab-radio.so", "/dev/shmem/lab-wpa.sh"
RESTART = "/dev/shmem/lab-restart.sh"
CONF = "coding_shell=%s/emu-coding.sh\nwpa_supplicant=%s\nwifi_iface=" % (PLUGIN, WRAPPER)
SCRIPT = "#!/bin/sh\nexport LD_PRELOAD=%s\nexec %s \"$@\" > /dev/null 2>&1\n" % (RADIO, WPA)
STOP = "slay -f lab-wpa; kill $(cat /dev/shmem/netlink/netlink.pid)\n"     # the plugin starts the daemon again
# What a restart of the unit changes for NetLink: RAM is empty, and the coding is stored or dropped. The interface of
# the Wi-Fi client is there only when it was stored (wcl0 is missing here, tap0 plays it).
AFTER_RESTART = """#!/bin/sh
rm -f /dev/shmem/netlink/coding-written /dev/shmem/netlink/wifi-scan
if [ "$1" = dropped ]; then echo NICHT_AKTIV > /dev/shmem/emu-coding.WLAN_CLIENT; iface=wcl; else iface=tap; fi
echo "%s$iface" > %s/netlink.conf
%s""" % (CONF, PLUGIN, STOP)
FORGET = ("rm -rf /var/opt/netlink/setup.conf /var/opt/netlink/coding-pending.txt /var/opt/netlink/wpa "
          "/var/opt/netlink/backups /dev/shmem/emu-coding.*; "
          "for f in coding-written wifi-scan esp-scan setup-request; do rm -f /dev/shmem/netlink/$f; done; ") + STOP

def put(text, remote):
    """Writes a small text file into the unit."""
    with tempfile.NamedTemporaryFile("w", suffix=".txt") as local:
        local.write(text)
        local.flush()
        guest.upload(local.name, remote)


def setup():
    """Installs the stand-ins and starts NetLink with them, without a chosen path."""
    programs = sorted(glob.glob(FIRMWARE))
    if not programs:
        sys.exit("no firmware with wpa_supplicant in %s" % FIRMWARE)
    with tempfile.TemporaryDirectory() as folder:
        built = os.path.join(folder, "radio.so")
        subprocess.run(["bash", "-c", "source vendor/nbte/c/qnx-build.sh; qnx_lib \"$1\" radio.so tools/emu_radio.c",
                        "-", built], cwd=APP, check=True, stdout=subprocess.DEVNULL)
        guest.upload(built, RADIO)
    guest.upload(programs[-1], WPA)
    guest.upload(os.path.join(APP, "tools", "emu-coding.sh"), PLUGIN + "/emu-coding.sh")
    put(SCRIPT, WRAPPER)
    put(AFTER_RESTART, RESTART)
    put(CONF + "wcl\n", PLUGIN + "/netlink.conf")
    guest.ssh("ifconfig tap0 create; ifconfig tap0 up; " + FORGET, capture=True)


def remove():
    """The unit as NetLink's package alone leaves it."""
    guest.ssh("rm -f %s/netlink.conf %s/emu-coding.sh; %s rm -f %s %s %s %s"
              % (PLUGIN, PLUGIN, FORGET, WPA, RADIO, WRAPPER, RESTART), capture=True)


if __name__ == "__main__":
    {"setup": setup, "remove": remove}.get(sys.argv[1] if len(sys.argv) == 2 else "", lambda: sys.exit(__doc__))()
