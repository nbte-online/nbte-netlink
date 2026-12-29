"""NetLink Setup end to end on the host: the real daemon (netlink-host serve) walks the LTE path against fake
system tools - a coding shell, ifconfig, dhcp.client, pfctl, pidin - kept in a temp dir (`tool_dir=`), plus the fake
DNS / HTTP servers of test_netlink for the internet check.

    python3 -m unittest NetLink.tests.test_setup_run        (from apps/)
"""
import glob
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

try:
    from .test_netlink import APP, DAEMON, FakeDns, FakeWeb
except ImportError:                                  # run as a top-level module (unittest discover -s tests)
    from test_netlink import APP, DAEMON, FakeDns, FakeWeb

OFF = "va_PAN_PROFILE_nicht_aktiv"
ANCHOR_RULES = "pass quick on uap0 proto udp from any to any port = 67\n"

IFCONFIG = "lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 33192\n\tinet 127.0.0.1 netmask 0xff000000\n"
ECM_UP = "ecm0: flags=8843<UP,BROADCAST,RUNNING,SIMPLEX,MULTICAST> mtu 1500\n"
# the host check goes out over 127.0.0.1, so the fake ecm0 gets that address: "online through ecm0"
ECM_ADDR = ECM_UP + "\tinet 127.0.0.1 netmask 0xfffffff0 broadcast 172.20.10.15\n"

TOOLS = {
    # like sysetshellevo: no line break between the two store answers, change numbers in hex, the value of `setc`
    # is what `getc` shows even when the store only stays pending; `restart` in the test drops what was not stored
    "coding": r"""#!/bin/sh
F=@FAKE@
G=NETZWERK
while read -r cmd arg; do
  echo "$cmd $arg" >> $F/coding.log
  case "$cmd" in
    getstate) echo "#STATE: $(cat $F/state)" ;;
    getlast) echo "#LAST STORED CHANGE_ID=$(cat $F/last)" ;;
    getc) printf '  NAME: %s\n  FUNC: %s\n VALUE: %s\n' $G "$arg" "$(cat $F/value)" ;;
    setc) [ -f $F/nostick ] || echo "${arg#*=}" > $F/value; echo "#SET RESULT: OK" ;;
    store) id=$(printf '0x%.2x' $(($(cat $F/last) + 1)))
           if [ -f $F/refuse ]; then
             printf "#STORED\n#PENDING CHANGE_ID=%sStore will be executed only in 'FullyOperable' state.\n" $id
           elif [ -f $F/late ]; then
             printf '#STORED\n#PENDING CHANGE_ID=%s#LAST STORED CHANGE_ID=%s\n' $id $(cat $F/last)
           else
             echo $id > $F/last; cp $F/value $F/stored
             printf '#STORED\n#PENDING CHANGE_ID=%s#LAST STORED CHANGE_ID=%s\n' $id $id
           fi ;;
    dumpc) [ -f $F/nodump ] && { echo "#ERROR: dump"; continue; }
           case "$arg" in          # as the real one: a group is one hexadecimal value, no parameter names in it
             $G) echo "SysetShell> setc $G=00$(cksum < $F/value | cut -c1-4)" ;;
             $G.WLAN_CLIENT|WLAN_CLIENT) echo "SysetShell> setc $G.WLAN_CLIENT=$(cat $F/value)" ;;
             *) echo "#ERROR: unknown key $arg" ;;
           esac ;;
    caflist) echo "$G.WLAN_CLIENT.NICHT_AKTIV=0x00"; echo "$G.WLAN_CLIENT.AKTIV=0x01" ;;
    exit) exit 0 ;;
  esac
done
""",
    "usb": "#!/bin/sh\ncat @FAKE@/usb\n",
    "mount": "#!/bin/sh\necho \"$@\" >> @FAKE@/mount.log\ncp @FAKE@/up @FAKE@/ifconfig\n",
    "route": "#!/bin/sh\necho \"$@\" >> @FAKE@/route.log\n",
    "ifconfig": r"""#!/bin/sh
F=@FAKE@
echo "$@" >> $F/ifconfig.log
case "$*" in
    -a) cat $F/ifconfig ;;
    ecm0) grep ecm0 $F/ifconfig ;;
    *192.168.8.100*) cp $F/static $F/ifconfig ;;
esac
""",
    "wpa": "#!/bin/sh\nFAKE=@FAKE@ exec \"%s\" \"%s\" \"$@\"\n" % (
        sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_wpa.py")),
    "pidin": "#!/bin/sh\necho '     pid Arguments'\ncat @FAKE@/pidin 2>/dev/null\n",
    "dhcp.client": "#!/bin/sh\ngrep -q 'pass quick on [ew]c[ml]0 all' @FAKE@/pf-filter_USB || exit 1\n"
                   "echo \"$@\" >> @FAKE@/dhcp.log\ncp @FAKE@/ifconfig.lease @FAKE@/ifconfig\n",
    "pfctl": r"""#!/bin/sh
F=@FAKE@
echo "$@" >> $F/pfctl.log
A=""
while [ $# -gt 0 ]; do
  case "$1" in
    -a) A="$2"; shift ;;
    -s) echo "No ALTQ support in kernel"; cat $F/pf-$A 2>/dev/null; exit 0 ;;
    -f) cat "$2" > $F/pf-$A; exit 0 ;;
    -F) : > $F/pf-$A; exit 0 ;;
  esac
  shift
done
exit 1
""",
}


class FirewalledWeb(FakeWeb):
    """FakeWeb behind the fake pf: nothing gets through until our pass rule is in the anchor."""
    anchor = ""

    def do_GET(self):
        with open(FirewalledWeb.anchor) as f:
            if not re.search("pass quick on (ecm|wcl)0", f.read()):
                self.close_connection = True
                self.send_error(503)
                return
        if self.path.startswith("/api/"):
            if self.path.endswith("SesTokInfo"):
                body = "<SesInfo>sid=sample</SesInfo><TokInfo>sample</TokInfo>"
            elif (self.headers.get("Cookie") != "sid=sample" or
                  self.headers.get("__RequestVerificationToken") != "sample"):
                self.send_error(403)
                return
            elif self.path.endswith("monitoring/status"):
                body = "<SimStatus>1</SimStatus><SignalIcon>4</SignalIcon><ConnectionStatus>901</ConnectionStatus>"
            elif self.path.endswith("net/current-plmn"):
                body = "<FullName>Orange</FullName>"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body.encode())
            return
        super().do_GET()


def setUpModule():
    subprocess.run([os.path.join(APP, "build.sh"), "--host-only"], check=True, stdout=subprocess.DEVNULL)


class UsbPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nl-setup-")
        self.state = os.path.join(self.tmp, "state")
        self.plugin = os.path.join(self.tmp, "plugin")
        self.fake = os.path.join(self.tmp, "fake")
        self.bin = os.path.join(self.tmp, "bin")
        for d in (self.state, self.plugin, self.fake, self.bin):
            os.mkdir(d)
        for name, text in TOOLS.items():
            p = os.path.join(self.bin, name)
            self.write(p, text.replace("@FAKE@", self.fake))
            os.chmod(p, stat.S_IRWXU)
        for name, text in (("value", "NICHT_AKTIV"), ("stored", "NICHT_AKTIV"), ("state", "FullyOperable"),
                           ("last", "0x09")):
            self.write(self.f(name), text + "\n")
        self.write(self.f("ifconfig"), IFCONFIG)
        self.write(self.f("ifconfig.lease"), IFCONFIG + ECM_ADDR)
        self.write(self.f("pf-filter_USB"), ANCHOR_RULES)
        FakeWeb.hits = []
        FirewalledWeb.anchor = self.f("pf-filter_USB")
        self.web = ThreadingHTTPServer(("127.0.0.1", 0), FirewalledWeb)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.dns = FakeDns()
        self.dns.start()
        self.data = os.path.join(self.tmp, "var", "opt", "netlink")
        self.deck_backup = os.path.join(self.tmp, "var", "opt", "nbtdeck", "backup")
        self.write(self.f("usb"), "USB 0\nDevice Address : 3\nVendor : 0x3566\nProduct : 0x2001\n")
        self.write(self.f("up"), IFCONFIG + ECM_UP)
        self.write(self.f("static"), IFCONFIG + ECM_ADDR.replace("127.0.0.1", "192.168.8.100"))
        self.conf = os.path.join(self.plugin, "netlink.conf")
        self.write(self.conf, "\n".join([
            "max_tries=1", "dns=127.0.0.1:%d" % self.dns.port, "dns_system=0", "route_probe=127.0.0.1",
            "http_port=%d" % self.web.server_address[1], "geo_host=geo.test", "weather_host=wx.test",
            "weather2_host=", "wifi_sources=", "coding_shell=" + os.path.join(self.bin, "coding"),
            "data_dir=" + self.data,
            "deck_backup=" + self.deck_backup, "tool_dir=" + self.bin, "coding_timeout=5", ""]))
        self.proc = None

    def tearDown(self):
        self.stop()
        self.web.shutdown()
        self.web.server_close()
        self.dns.sock.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- helpers ----
    @staticmethod
    def write(path, text):
        with open(path, "w") as f:
            f.write(text)

    @staticmethod
    def read(path):
        try:
            with open(path) as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def f(self, name):
        return os.path.join(self.fake, name)

    def start(self):
        self.proc = subprocess.Popen([DAEMON, "serve", "--state", self.state, "--conf", self.conf],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        self.proc = None

    def request(self, text):
        path = os.path.join(self.state, "setup-request")
        deadline = time.time() + 10
        while os.path.exists(path) and time.time() < deadline:     # one request at a time
            time.sleep(0.1)
        self.write(path, text)

    def screen(self):
        return self.read(os.path.join(self.state, "setup.txt")).split("\n")

    def wait_for(self, text, timeout=25):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if any(text in line for line in self.screen()):
                return self.screen()
            time.sleep(0.2)
        self.fail("'%s' not on the Setup screen:\n%s\n--- log\n%s" % (
            text, "\n".join(self.screen()), self.read(os.path.join(self.state, "netlink.log"))[-3000:]))

    # ---- tests ----
    def try_variants(self, text, timeout=150):
        """Press Try again before each next iPhone variant until the screen shows `text`."""
        end = time.time() + timeout
        while time.time() < end:
            screen = self.screen()
            if text in str(screen):
                return
            if "Try again starts" in str(screen):
                self.request("retry")
                time.sleep(2)
            time.sleep(0.2)
        self.fail("timeout: %s\n%s" % (text, self.screen()))

    def test_iphone_modes_then_ipheth(self):
        self.write(self.f("usb"), "USB 0\nDevice Address : 3\nVendor : 0x05ac\nProduct : 0x12af\n")
        self.write(self.f("pf-filter_USB"), "pass quick on ecm0 all\n")
        sock = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, sock)
        os.mkdir(os.path.join(sock, "dev"))
        self.write(os.path.join(sock, "dev/socket"), "")
        helper = os.path.join(self.plugin, "netlink-qnx")
        self.write(self.conf, self.read(self.conf) + "usb_sock=" + sock + "\nself=" + helper +
                   "\nusb_risky=1\nusb_phone_test=1\n")
        self.write(helper, """#!/bin/sh
if [ "$1" = usbmode ]; then
    echo "$2" >> @FAKE@/modes
    if [ "$2" = 0 ]; then echo "GET_MODE length=4 reply=3:3:3:0"
    else echo "SET_MODE mode=$2 length=1 result=0"; fi
    exit 0
fi
[ "$1" = ipheth ] || exit 1
echo 'carrier=1 mac=02:03:04 dhcp=bound rx=2 tx=2' > "$5/ipheth-status"
printf '127.0.0.1 127.0.0.2 255.255.255.240' > "$5/ipheth-lease"
exec sleep 30
""".replace("@FAKE@", self.fake))
        os.chmod(helper, stat.S_IRWXU)
        self.write(os.path.join(self.bin, "mount"), "#!/bin/sh\nexit 1\n")
        self.write(self.f("tun"), ECM_ADDR.replace("ecm0", "tun0"))
        self.write(os.path.join(self.bin, "ifconfig"), """#!/bin/sh
echo "$@" >> @FAKE@/ifconfig.log
case "$*" in
    -l) echo lo0 ;;
    tun0) cat @FAKE@/tun ;;
esac
""".replace("@FAKE@", self.fake))
        self.start()
        self.request("path usb-setup")
        self.try_variants("Done: the internet works")
        self.assertEqual(self.read(self.f("modes")).split(), ["0", "3", "5", "4", "1"])
        report = self.read(os.path.join(self.state, "usb-setup.txt"))
        self.assertIn("variant=E", report)
        self.assertIn("dhcp=bound", report)
        self.assertNotIn("127.0.", report)
        self.assertIn("usb_variant=E", self.read(os.path.join(self.data, "setup.conf")))
        self.assertFalse(self.read(self.f("dhcp.log")))
        self.request("reset")
        self.wait_for("No path chosen")
        self.assertIn("tun0 destroy", self.read(self.f("ifconfig.log")))
        self.assertIn("delete default 127.0.0.2", self.read(self.f("route.log")))

    def test_iphone_never_touches_the_main_stack(self):
        """Without usb_risky=1 the main io-pkt (stock CarPlay's) and the iPhone USB mode stay untouched."""
        self.write(self.f("usb"), "USB 0\nDevice Address : 3\nVendor : 0x05ac\nProduct : 0x12af\n")
        sock = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, sock)
        os.mkdir(os.path.join(sock, "dev"))
        self.write(os.path.join(sock, "dev/socket"), "")
        self.write(self.conf, self.read(self.conf) + "usb_sock=" + sock + "\nusb_phone_test=1\n")
        os.makedirs(self.data, exist_ok=True)
        self.write(os.path.join(self.data, "setup.conf"), "path=esp-usb\nusb_variant=B\n")
        self.write(os.path.join(self.bin, "mount"), """#!/bin/sh
echo "[$SOCK] $@" >> @FAKE@/mount.log
exit 1
""".replace("@FAKE@", self.fake))
        self.write(os.path.join(self.bin, "ifconfig"), "#!/bin/sh\n[ \"$*\" = -l ] && echo lo0\nexit 0\n")
        self.start()
        self.request("path usb-setup")
        self.try_variants("All variants failed")
        self.assertFalse(os.path.exists(os.path.join(self.data, "usb-trying")))
        mounts = self.read(self.f("mount.log")).splitlines()
        self.assertTrue(mounts)
        self.assertFalse([m for m in mounts if m.startswith("[]")])
        self.assertFalse(os.path.exists(self.f("modes")))

    def phone_that_never_connects(self, conf):
        self.write(self.f("usb"), "USB 0\nDevice Address : 3\nVendor : 0x05ac\nProduct : 0x12af\n")
        sock = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, sock)
        os.mkdir(os.path.join(sock, "dev"))
        self.write(os.path.join(sock, "dev/socket"), "")
        self.write(self.conf, self.read(self.conf) + "usb_sock=" + sock + "\n" + conf)
        self.write(os.path.join(self.bin, "mount"),
                   "#!/bin/sh\necho \"$@\" >> @FAKE@/mount.log\nexit 1\n".replace("@FAKE@", self.fake))
        self.write(os.path.join(self.bin, "ifconfig"), "#!/bin/sh\n[ \"$*\" = -l ] && echo lo0\nexit 0\n")

    def test_iphone_test_is_off_and_an_old_choice_does_not_resume(self):
        """NetLink 0.5.3 took the test up again at every start, so a crash came back until the port was empty."""
        self.phone_that_never_connects("")
        os.makedirs(self.data, exist_ok=True)
        saved = os.path.join(self.data, "setup.conf")
        self.write(saved, "path=usb-setup\nssid=Home\npsk=12345678\n")
        self.start()
        self.wait_for("does not resume")
        self.assertIn("path=none", self.read(saved))
        self.assertIn("ssid=Home", self.read(saved))
        self.request("path usb-setup")
        self.wait_for("switched off")
        time.sleep(3)
        self.assertFalse(self.read(self.f("mount.log")))
        self.assertFalse(os.path.exists(os.path.join(self.state, "usb-test")))

    def test_iphone_variant_that_ended_in_a_restart_is_barred(self):
        self.phone_that_never_connects("usb_phone_test=1\n")
        mark = os.path.join(self.data, "usb-trying")
        self.start()
        self.request("path usb-setup")
        self.wait_for("Trying variant A")
        self.assertEqual(self.read(mark), "A\n")
        self.stop()                                             # the head unit goes down in the middle of A
        time.sleep(1)                                           # a mount already started writes its log line
        shutil.rmtree(self.state)                               # /dev/shmem does not survive it
        os.mkdir(self.state)
        self.write(self.f("mount.log"), "")
        self.start()
        self.wait_for("Variant A ended in a restart")
        self.assertFalse(os.path.exists(mark))
        report = self.read(os.path.join(self.state, "usb-setup.txt"))
        self.assertIn("A starts", report)
        self.assertIn("A cut off by a restart", report)
        time.sleep(3)
        self.assertFalse(self.read(self.f("mount.log")))        # nothing starts by itself
        self.request("path usb-setup")
        self.wait_for("Trying variant C")
        self.assertEqual(self.read(mark), "C\n")
        self.assertEqual(self.read(os.path.join(self.data, "usb-crashed")), "A\n")

    def test_iphone_test_stops_when_usb_stops_answering(self):
        self.phone_that_never_connects("usb_phone_test=1\n")
        self.start()
        self.request("path usb-setup")
        self.wait_for("Trying variant A")
        self.write(os.path.join(self.bin, "usb"), "#!/bin/sh\nexit 1\n")
        self.wait_for("All variants failed", timeout=60)
        self.assertEqual(self.read(os.path.join(self.data, "usb-crashed")), "A\n")
        self.assertIn("does not answer", self.read(os.path.join(self.state, "usb-setup.txt")))

    def test_iphone_fallback_and_reset(self):
        self.write(self.f("usb"), "USB 0\nDevice Address : 3\nVendor : 0x05ac\nProduct : 0x12af\nSerial : OMIT-ME\n")
        self.write(self.f("pf-filter_USB"), "pass quick on ecm0 all\n")
        sock = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, sock)
        os.mkdir(os.path.join(sock, "dev"))
        self.write(os.path.join(sock, "dev/socket"), "")
        self.write(self.conf, self.read(self.conf) + "usb_sock=" + sock + "\nusb_risky=1\nusb_phone_test=1\n")
        self.write(os.path.join(self.bin, "mount"), """#!/bin/sh
echo "$SOCK $@" >> @FAKE@/mount.log
[ -z "$SOCK" ] || exit 1
touch @FAKE@/mounted
""".replace("@FAKE@", self.fake))
        self.write(os.path.join(self.bin, "ifconfig"), """#!/bin/sh
echo "$@" >> @FAKE@/ifconfig.log
case "$*" in
    -l) if [ -f @FAKE@/mounted ]; then echo "lo0 ecm1 ecm0"; else echo "lo0 ecm1"; fi ;;
    ecm0) cat @FAKE@/ifconfig ;;
esac
""".replace("@FAKE@", self.fake))
        self.start()
        self.request("path usb-setup")
        self.try_variants("Done: the internet works")
        report = self.read(os.path.join(self.state, "usb-setup.txt"))
        self.assertEqual(report.count("variant="), 2)
        self.assertIn("variant=B", report)
        self.assertIn("address=yes internet=yes", report)
        self.assertNotIn("OMIT-ME", report)
        self.assertIn("usb_variant=B", self.read(os.path.join(self.data, "setup.conf")))
        self.stop()
        os.unlink(self.f("mounted"))
        self.write(self.f("ifconfig"), IFCONFIG)
        self.write(os.path.join(self.state, "setup.txt"), "")
        self.write(self.f("mount.log"), "")
        os.unlink(os.path.join(self.data, "usb-trying"))        # as two minutes of a working link leave it
        self.start()
        self.wait_for("does not resume")
        self.request("path usb-setup")
        self.wait_for("Done: the internet works")
        mounts = self.read(self.f("mount.log")).splitlines()
        self.assertEqual(len(mounts), 1)
        self.assertIn("vid=0x05ac,did=0x12af,verbose=1 /lib/devnp-usbdnet.so", mounts[0])
        self.assertNotIn(sock, mounts[0])
        self.request("reset")
        self.wait_for("No path chosen")
        self.assertIn("ecm0 destroy", self.read(self.f("ifconfig.log")))
        self.assertNotIn("ecm1 destroy", self.read(self.f("ifconfig.log")))

    def test_migration_and_automatic_lte(self):
        old = os.path.join(self.plugin, "setup.conf")
        self.write(old, "path=lte-usb\n")
        os.mkdir(os.path.join(self.plugin, "backups"))
        self.write(os.path.join(self.plugin, "backups", "pan-before.txt"), OFF)
        self.start()
        self.wait_for("Done: the internet works", 40)
        self.wait_for("LTE: connected, signal 4/5, Orange")
        for name, mode in [("", 0o700), ("backups", 0o700), ("setup.conf", 0o600), ("backups/pan-before.txt", 0o600)]:
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.data, name)).st_mode), mode)
        self.assertEqual(self.read(os.path.join(self.data, "backups", "pan-before.txt")), OFF)
        self.assertIn("-T io-pkt -o busnum=0,devnum=3", self.read(self.f("mount.log")))
        log = self.read(os.path.join(self.state, "netlink.log"))
        self.assertIn("setup: USB devices: 0:3 3566:2001", log)
        self.assertIn("setup: LTE: connected, signal 4/5, Orange", log)
        self.assertEqual(self.read(self.f("dhcp.log")).strip(), "-i ecm0 -n")
        self.assertIn("add default 192.168.8.1", self.read(self.f("route.log")))
        self.assertEqual(self.read(FirewalledWeb.anchor), ANCHOR_RULES + "pass quick on ecm0 all\n")
        self.stop()
        self.write(old, "path=wifi\n")
        os.unlink(os.path.join(self.state, "setup.txt"))
        self.start()
        self.wait_for("LTE: connected")
        self.request("reset")
        self.wait_for("No path chosen")
        self.assertEqual(self.read(FirewalledWeb.anchor), ANCHOR_RULES)
        self.assertIn("delete default 192.168.8.1", self.read(self.f("route.log")))
        self.assertIn("ecm0 127.0.0.1 delete", self.read(self.f("ifconfig.log")))
        self.assertIn("ecm0 destroy", self.read(self.f("ifconfig.log")))

    def test_setup_restored_from_installer_backup(self):
        """An old App Installer replaced the plugin folder: the newest backup with setup.conf is taken."""
        for stamp, path in (("100", "esp-usb"), ("300", "lte-usb")):
            folder = os.path.join(self.deck_backup, "NetLink." + stamp)
            os.makedirs(os.path.join(folder, "backups"))
            self.write(os.path.join(folder, "setup.conf"), "path=%s\n" % path)
            self.write(os.path.join(folder, "backups", "pan-before.txt"), OFF)
        os.makedirs(os.path.join(self.deck_backup, "NetLink.900"))      # newer, but without a setup
        self.start()
        self.wait_for("LTE: connected", 40)
        self.assertEqual(self.read(os.path.join(self.data, "setup.conf")).splitlines()[0], "path=lte-usb")
        self.assertEqual(self.read(os.path.join(self.data, "backups", "pan-before.txt")), OFF)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.data, "setup.conf")).st_mode), 0o600)

    def test_lte_recovers_after_stick_pulled(self):
        """The stick goes away (unplugged, rebooted) and comes back: NetLink reconnects without the screen."""
        self.write(os.path.join(self.plugin, "setup.conf"), "path=lte-usb\n")
        os.makedirs(os.path.join(self.plugin, "backups"))
        self.write(os.path.join(self.plugin, "backups", "pan-before.txt"), OFF)
        self.start()
        self.wait_for("LTE: connected", 40)
        self.write(self.f("usb"), "")
        self.write(self.f("ifconfig"), IFCONFIG)
        self.wait_for(">> Plug in the LTE stick")
        self.write(self.f("usb"), "USB 0\nDevice Address : 3\nVendor : 0x3566\nProduct : 0x2001\n")
        self.wait_for("LTE: connected", 60)
        self.assertEqual(self.read(self.f("mount.log")).count("io-pkt"), 2)
        self.assertGreaterEqual(self.read(self.f("route.log")).count("add default 192.168.8.1"), 2)

    def test_lte_stick_on_the_second_bus(self):
        """The unit has two USB controllers: the driver is told the bus, else it only looks on bus 0."""
        self.write(os.path.join(self.plugin, "setup.conf"), "path=lte-usb\n")
        os.makedirs(os.path.join(self.plugin, "backups"))
        self.write(os.path.join(self.plugin, "backups", "pan-before.txt"), OFF)
        self.write(self.f("usb"), "USB 0\nUSB 1\nDevice Address : 2\nVendor : 0x3566\nProduct : 0x2001\n")
        self.start()
        self.wait_for("LTE: connected", 40)
        self.assertIn("-o busnum=1,devnum=2", self.read(self.f("mount.log")))

    def test_stick_seen_without_lte_path(self):
        """No path chosen, an LTE stick in the port: the Setup screen says what the car sees."""
        self.start()
        self.wait_for("LTE stick in the USB port:")
        self.wait_for("choose LTE USB modem to use it")
        self.assertIn("setup: LTE stick in the USB port", self.read(os.path.join(self.state, "netlink.log")))
        self.write(self.f("usb"), "USB 0\nDevice Address : 3\nClass : 0xff\nVendor : 0x12d1\nProduct : 0x1f01\n")
        self.wait_for("USB modem, not in HiLink mode:", 20)
        self.write(self.f("usb"), "")
        deadline = time.time() + 20
        while time.time() < deadline and any("USB modem" in line for line in self.screen()):
            time.sleep(0.5)
        self.assertFalse(any("USB modem" in line or "LTE stick in" in line for line in self.screen()))

    def test_hidden_and_wrong_device(self):
        self.write(os.path.join(self.plugin, "setup.conf"), "path=bt-phone\n")
        self.write(self.f("usb"), "USB 0\nDevice Address : 3\nClass : 0xff\n")
        self.start()
        self.wait_for("No path chosen")
        self.request("path lte-usb")
        self.wait_for("Modem mode?")
        self.assertFalse(os.path.exists(self.f("mount.log")))

    def test_silent_esp_restarts_the_link(self):
        """A live pump without ESP32 replies is no link: the daemon restarts it (car 2026-12-18)."""
        self.write(self.f("usb"), "USB 0\nDevice Address : 3\nVendor : 0x10c4\nProduct : 0xea60\n")
        sock = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, sock)
        os.makedirs(os.path.join(sock, "dev"))
        self.write(os.path.join(sock, "dev/socket"), "")
        self.write(os.path.join(sock, "dev/tun0"), "")
        os.makedirs(os.path.join(self.bin, "dev"))
        self.write(os.path.join(self.bin, "dev", "serusb1"), "")
        pump = os.path.join(self.plugin, "fake-pump")
        self.write(pump, "#!/bin/sh\necho start >> @FAKE@/pump.log\nexec sleep 300\n".replace("@FAKE@", self.fake))
        os.chmod(pump, stat.S_IRWXU)
        self.write(os.path.join(self.state, "esp-status"), "ok nbt_esp32 1.1.0 wifi=up ssid=Old ip=10.0.0.2")
        self.write(self.conf, self.read(self.conf) + "usb_sock=%s\nself=%s\nesp_quiet=3\n" % (sock, pump))
        self.start()
        self.request("path esp-usb")
        deadline = time.time() + 40
        while time.time() < deadline and self.read(self.f("pump.log")).count("start") < 2:
            time.sleep(0.5)
        self.assertGreaterEqual(self.read(self.f("pump.log")).count("start"), 2)
        self.assertNotIn("Done: the internet works", "\n".join(self.screen()))

    def stick_driver(self):
        """A stand-in for wifistick: shows the status and the lease the test wrote, and says how it ended."""
        self.write(self.f("usb"), "USB 0\nDevice Address : 3\nVendor : 0x2357\nProduct : 0x012e\n")
        sock = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, sock)
        os.makedirs(os.path.join(sock, "dev"))
        self.write(os.path.join(sock, "dev/socket"), "")
        program = os.path.join(self.plugin, "wifistick-qnx")
        self.write(program, """#!/bin/sh
F=@FAKE@
echo "$@" >> $F/stick.log
trap 'echo ended >> $F/stick.log; exit 0' TERM
while :; do
  cat "$6" > $F/stick-network 2>/dev/null || : > $F/stick-network
  cp $F/stick-status $2/wifistick-status
  if [ -f $F/stick-lease ]; then cp $F/stick-lease $2/wifistick-lease; else rm -f $2/wifistick-lease; fi
  sleep 0.2
done
""".replace("@FAKE@", self.fake))
        os.chmod(program, stat.S_IRWXU)
        self.write(self.f("stick-status"), "choose Choose the hotspot\n")
        self.write(os.path.join(self.bin, "ifconfig"), """#!/bin/sh
F=@FAKE@
echo "$@" >> $F/ifconfig.log
case "$*" in
    -a) cat $F/ifconfig ;;
    tun0) [ -f $F/tun ] ;;
    "tun0 create") : > $F/tun ;;
    *delete) cp $F/plain $F/ifconfig ;;
    tun0*netmask*) cp $F/tun-up $F/ifconfig ;;
esac
""".replace("@FAKE@", self.fake))
        self.write(self.f("plain"), IFCONFIG)
        self.write(self.f("tun-up"), IFCONFIG + ECM_ADDR.replace("ecm0", "tun0"))
        self.write(self.conf, self.read(self.conf) + "usb_sock=%s\n" % sock)

    def wait_file(self, name, text, timeout=15):
        end = time.time() + timeout
        while text not in self.read(self.f(name)):
            self.assertLess(time.time(), end, "%s: %r" % (name, self.read(self.f(name))))
            time.sleep(0.1)

    def test_wifi_stick(self):
        """From the choice in the menu to the internet, another hotspot, a lost link, and the end."""
        self.stick_driver()
        self.write(self.f("pf-filter_USB"), "pass quick on ecm0 all\n")   # our own stack has no firewall
        self.start()
        self.request("path wifi-stick")
        self.wait_file("stick.log", "/dev/tun0")
        self.assertIn("tun0 create", self.read(self.f("ifconfig.log")))
        self.request("hotspot\nPhone\nwrong horse\n")
        self.wait_file("stick-network", "Phone\nwrong horse\n")
        self.write(self.f("stick-status"), "password The password is wrong\n")
        self.wait_for("Wrong password")
        self.request("hotspot\nPhone\ncorrect horse\n")
        self.wait_file("stick-network", "correct horse")
        self.write(self.f("stick-lease"), "172.20.10.5 172.20.10.1 255.255.255.240\n")
        self.write(self.f("stick-status"), "online The hotspot is joined\n")
        self.wait_for("Done: the internet works", 40)
        self.assertIn("tun0 172.20.10.5 172.20.10.1 netmask 255.255.255.240 up", self.read(self.f("ifconfig.log")))
        self.assertIn("add default 172.20.10.1", self.read(self.f("route.log")))
        self.assertEqual(self.read(self.f("stick.log")).count("--state"), 1)
        os.unlink(self.f("stick-lease"))
        self.write(self.f("stick-status"), "not-found The hotspot is not seen\n")
        self.wait_file("ifconfig.log", "tun0 172.20.10.5 delete")
        self.request("path none")
        self.wait_file("stick.log", "ended")
        end = time.time() + 10
        while os.path.exists(os.path.join(self.state, "wifistick-conf")):
            self.assertLess(time.time(), end, "the password stays in RAM")
            time.sleep(0.1)
        self.assertNotIn("horse", self.read(os.path.join(self.state, "netlink.log")))

    def test_esp_survives_plugin_replacement(self):
        self.start()
        self.request("path esp-usb")
        self.wait_for("Plug in the ESP32")
        self.stop()
        os.rename(self.plugin, self.plugin + "-old")
        os.mkdir(self.plugin)
        self.write(self.conf, self.read(os.path.join(self.plugin + "-old", "netlink.conf")))
        os.unlink(os.path.join(self.state, "setup.txt"))
        self.start()
        self.wait_for("Plug in the ESP32")

    def restart_unit(self):
        """What a head unit restart does: RAM files are gone, a coding change that was only pending too."""
        self.stop()
        shutil.copy(self.f("stored"), self.f("value"))
        shutil.rmtree(self.state)
        os.mkdir(self.state)
        self.start()

    def ask_for_coding(self):
        self.start()
        self.request("path wifi-client")
        self.wait_for("Needs one coding change")

    def test_wifi_client_coding(self):
        """Coded from the screen after Confirm, stored, kept over the restart; then the hotspot is joined."""
        self.wifi_client()
        self.ask_for_coding()
        self.assertNotIn("setc", self.read(self.f("coding.log")))
        self.request("confirm")
        self.wait_for("Coded. Restart the head unit")
        self.assertIn("setc NETZWERK.WLAN_CLIENT=AKTIV\nstore", self.read(self.f("coding.log")))
        self.assertEqual(self.read(self.f("stored")), "AKTIV\n")
        self.assertEqual(self.read(os.path.join(self.data, "backups", "wlan-before.txt")), "NICHT_AKTIV\n")
        dump, = glob.glob(os.path.join(self.data, "backups", "coding-*.txt"))
        self.assertRegex(self.read(dump), r"\ANETZWERK\.WLAN_CLIENT=NICHT_AKTIV\n(?s:.*)setc NETZWERK=00\d+\n"
                                          r"(?s:.*)setc NETZWERK\.WLAN_CLIENT=NICHT_AKTIV\n")
        self.assertNotIn("did not dump", self.read(os.path.join(self.state, "netlink.log")))
        record = os.path.join(self.data, "coding-pending.txt")
        self.assertEqual(self.read(record), "WLAN_CLIENT=AKTIV\n")
        self.restart_unit()                                  # no wcl0 yet: nothing is written again
        self.wait_for("Coded, waiting for the Wi-Fi")
        self.assertFalse(os.path.exists(record))
        self.assertEqual(self.read(self.f("coding.log")).count("setc"), 1)
        self.write(self.f("ifconfig"), IFCONFIG + ECM_UP.replace("ecm0", "wcl0"))
        self.write(self.f("ifconfig.lease"), IFCONFIG + ECM_ADDR.replace("ecm0", "wcl0"))
        self.wait_for("Turn on the iPhone hotspot")
        self.request("hotspot\nMy iPhone\nsecret-pass\n")
        self.wait_for("Done: the internet works", 60)
        log = self.read(self.f("wpa.log"))
        self.assertRegex(log, "^-i wcl0 -c .*wpa.conf -D wext\\n")
        self.assertIn("SET_NETWORK 0 ssid %s\n" % b"My iPhone".hex(), log)
        self.request("reset")
        self.wait_for("No path chosen")
        self.assertTrue(self.read(self.f("wpa.log")).endswith("TERMINATE\n"))

    def test_a_refused_dump_does_not_block_the_coding(self):
        """The value getc gave is the backup undo needs; the missing dump is in the log."""
        self.wifi_client()
        self.write(self.f("nodump"), "")
        self.ask_for_coding()
        self.request("confirm")
        self.wait_for("Coded. Restart the head unit")
        dump, = glob.glob(os.path.join(self.data, "backups", "coding-*.txt"))
        self.assertTrue(self.read(dump).startswith("NETZWERK.WLAN_CLIENT=NICHT_AKTIV\n"))
        self.assertIn("did not dump NETZWERK.WLAN_CLIENT", self.read(os.path.join(self.state, "netlink.log")))

    def test_without_a_place_for_the_backup_nothing_is_written(self):
        """No backup file, no coding: the unit's shell never gets a setc."""
        self.wifi_client()
        self.ask_for_coding()
        shutil.rmtree(os.path.join(self.data, "backups"), True)
        self.write(os.path.join(self.data, "backups"), "a file where the folder must be")
        self.request("confirm")
        self.wait_for("Backup failed: not written")
        self.assertNotIn("setc", self.read(self.f("coding.log")))

    def wifi_client(self, *networks):
        """The Wi-Fi client's program and the networks in the air: (level, lock, name)."""
        sockets = tempfile.mkdtemp(prefix="nl", dir="/tmp")          # a socket path has to be short
        self.addCleanup(shutil.rmtree, sockets, True)
        with open(self.conf, "a") as f:
            f.write("wpa_supplicant=%s\nwpa_dir=%s\nwpa_stock=%s/stock.\n" % (
                os.path.join(self.bin, "wpa"), sockets, sockets))
        networks = networks or ((-50, "wpa2", "My iPhone"),)
        self.write(self.f("air"), "".join("%d %s %s\n" % (a, b, c.encode().hex()) for a, b, c in networks))
        self.write(self.f("right"), "secret-pass\n")
        return sockets

    def coded(self):
        """The Wi-Fi client exists: NetLink starts with this path chosen."""
        self.write(self.f("ifconfig"), IFCONFIG + ECM_UP.replace("ecm0", "wcl0"))
        self.write(self.f("ifconfig.lease"), IFCONFIG + ECM_ADDR.replace("ecm0", "wcl0"))
        self.start()
        self.request("path wifi-client")
        self.wait_for("Turn on the iPhone hotspot")

    def networks(self, count):
        path = os.path.join(self.state, "wifi-scan")
        for _ in range(200):
            text = self.read(path) if os.path.exists(path) else ""
            if text.startswith("ok scan %d:" % count):
                return text
            time.sleep(0.1)
        self.fail("no list of %d networks: %r" % (count, text))

    def test_wifi_networks(self):
        """The list for "Choose the hotspot": strongest first, real letters, no open, hidden or repeated ones.

        196 is how the driver writes -60."""
        self.wifi_client((-80, "wpa2", "Home"), (-40, "wpa2", "\u0410\u0456\u0444\u043e\u043d"),
                         (-30, "open", "Cafe"), (196, "wpa2", "Home"), (-20, "wpa2", "\0\0\0"), (-90, "wpa2", ""))
        self.coded()
        self.assertEqual(self.networks(2), "ok scan 2: \u0410\u0456\u0444\u043e\u043d (-40) | Home (-60)")
        self.request("path wifi-client")                             # the path opened again from the menu
        time.sleep(3)
        self.assertEqual(self.read(self.f("wpa.log")).count("-i wcl0"), 1)      # nothing starts over

    def test_wifi_wrong_password(self):
        """Says so instead of waiting for ever; the right password entered later goes through."""
        self.wifi_client()
        self.coded()
        self.request("hotspot\nMy iPhone\nwrong-pass\n")
        self.wait_for("Wrong password? Enter it again")
        self.request("hotspot\nMy iPhone\nsecret-pass\n")
        self.wait_for("Done: the internet works", 60)
        self.assertIn("REMOVE_NETWORK 0", self.read(self.f("wpa.log")))

    def test_wifi_with_the_units_own_program(self):
        """The unit's network service starts the program on the interface, later than ours: ours ends, its is used."""
        sockets = self.wifi_client()
        self.write(self.f("stock.conf"), "ctrl_interface=%s/stock.wcl0\n" % sockets)
        os.mkdir(os.path.join(sockets, "stock.wcl0"))
        self.coded()
        self.networks(1)
        stock = subprocess.Popen([os.path.join(self.bin, "wpa"), "-i", "wcl0", "-c", self.f("stock.conf")])
        self.addCleanup(stock.wait)
        self.addCleanup(stock.kill)
        for _ in range(100):
            if "TERMINATE" in self.read(self.f("wpa.log")):
                break
            time.sleep(0.1)
        self.request("hotspot\nMy iPhone\nsecret-pass\n")
        self.wait_for("Done: the internet works", 60)
        self.request("reset")
        self.wait_for("No path chosen")
        self.assertIsNone(stock.poll())                              # not ours to stop
        log = self.read(self.f("wpa.log"))
        self.assertEqual(log.count("-i wcl0"), 2)
        self.assertEqual(log.count("TERMINATE"), 1)

    def test_wifi_after_a_restart_of_the_daemon(self):
        """The program outlives NetLink's daemon: the new daemon takes it over instead of starting a second one."""
        self.wifi_client()
        self.coded()
        self.request("hotspot\nMy iPhone\nsecret-pass\n")
        self.wait_for("Done: the internet works", 60)
        self.stop()
        os.unlink(os.path.join(self.state, "setup.txt"))
        self.start()
        self.wait_for("Done: the internet works", 60)
        self.assertEqual(self.read(self.f("wpa.log")).count("-i wcl0"), 1)
        self.request("reset")
        self.wait_for("No path chosen")


    def test_coding_waits_for_the_unit(self):
        """A unit that is still starting would only keep the change pending: nothing is written until it is ready."""
        self.write(self.f("state"), "ReadOnly\n")
        self.ask_for_coding()
        self.request("confirm")
        self.wait_for("The unit is still starting")
        self.assertNotIn("setc", self.read(self.f("coding.log")))
        self.write(self.f("state"), "FullyOperable\n")
        self.wait_for("Coded. Restart the head unit", 40)

    def test_coding_refused(self):
        self.write(self.f("refuse"), "")
        self.ask_for_coding()
        self.request("confirm")
        self.wait_for("Not stored: old value back")
        self.assertEqual(self.read(self.f("value")), "NICHT_AKTIV\n")
        self.assertFalse(os.path.exists(os.path.join(self.data, "coding-pending.txt")))

    def test_coding_did_not_take(self):
        self.write(self.f("nostick"), "")
        self.ask_for_coding()
        self.request("confirm")
        self.wait_for("Did not take: old value back")

    def test_coding_lost_at_the_restart(self):
        """The unit never says that it stored the change: say so, and say after the restart that it is gone."""
        self.write(self.f("late"), "")
        self.ask_for_coding()
        self.request("confirm")
        self.wait_for("The unit did not confirm it", 40)
        self.restart_unit()
        self.wait_for("The unit dropped the change")

    def test_coding_undo(self):
        self.ask_for_coding()
        self.request("confirm")
        self.wait_for("Coded. Restart the head unit")
        self.request("restore-coding")
        self.wait_for("Coding restored: restart the unit")
        self.assertEqual(self.read(self.f("stored")), "NICHT_AKTIV\n")
        self.request("path wifi-client")                     # opened again before the restart
        self.wait_for("Change undone. Restart the unit")

    def test_static_fallback(self):
        os.unlink(self.f("ifconfig.lease"))
        self.start()
        self.request("path lte-usb")
        self.wait_for("LTE: connected", 40)
        self.assertIn("ecm0 192.168.8.100 netmask 255.255.255.0 up", self.read(self.f("ifconfig.log")))
        self.request("reset")
        self.wait_for("No path chosen")
        self.assertIn("ecm0 192.168.8.100 delete", self.read(self.f("ifconfig.log")))

if __name__ == "__main__":
    unittest.main()
