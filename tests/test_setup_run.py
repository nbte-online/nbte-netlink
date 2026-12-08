"""NetLink Setup end to end on the host: the real daemon (netlink-host serve) walks the Bluetooth path against fake
system tools - a coding shell, ifconfig, dhcp.client, pfctl, pidin - kept in a temp dir (`tool_dir=`), plus the fake
DNS / HTTP servers of test_netlink for the internet check.

    python3 -m unittest NetLink.tests.test_setup_run        (from apps/)
"""
import glob
import os
import shutil
import stat
import subprocess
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
ON = "va_PAN_PROFILE"
ANCHOR_RULES = "pass quick on uap0 proto udp from any to any port = 67\n"

IFCONFIG = "lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 33192\n\tinet 127.0.0.1 netmask 0xff000000\n"
PAN_UP = "pan0: flags=8843<UP,BROADCAST,RUNNING,SIMPLEX,MULTICAST> mtu 1500\n"
# the host check goes out over 127.0.0.1, so the fake pan0 gets that address: "online through pan0"
PAN_ADDR = PAN_UP + "\tinet 127.0.0.1 netmask 0xfffffff0 broadcast 172.20.10.15\n"

TOOLS = {
    "coding": r"""#!/bin/sh
F=@FAKE@
while read -r cmd arg; do
  echo "$cmd $arg" >> $F/coding.log
  case "$cmd" in
    getc) echo "syset:> getc $arg"; echo "$arg = $(cat $F/pan)" ;;
    setc) echo "${arg#*=}" > $F/pending ;;
    store) [ -f $F/nostick ] || { [ -f $F/pending ] && mv $F/pending $F/pan; } ;;
    dumpc) echo "TELEFON_TELEMATIK_ONLINE.PAN_PROFILE = $(cat $F/pan)"
           echo "TELEFON_TELEMATIK_ONLINE.DUN_PROFILE = va_DUN_PROFILE_aktiv"
           echo "HMI.HMI_BRAND = va_HMI_BRAND_bmw" ;;
    exit) exit 0 ;;
  esac
done
""",
    "ifconfig": "#!/bin/sh\ncat @FAKE@/ifconfig\n",
    "pidin": "#!/bin/sh\necho '     pid Arguments'\ncat @FAKE@/pidin 2>/dev/null\n",
    "dhcp.client": "#!/bin/sh\necho \"$@\" >> @FAKE@/dhcp.log\ncp @FAKE@/ifconfig.lease @FAKE@/ifconfig\n",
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
            if "pass quick on pan0" not in f.read():
                self.close_connection = True
                self.send_error(503)
                return
        super().do_GET()


def setUpModule():
    subprocess.run([os.path.join(APP, "build.sh"), "--host-only"], check=True, stdout=subprocess.DEVNULL)


class BluetoothPathTests(unittest.TestCase):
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
        self.write(self.f("pan"), OFF + "\n")
        self.write(self.f("ifconfig"), IFCONFIG)
        self.write(self.f("ifconfig.lease"), IFCONFIG + PAN_ADDR)
        self.write(self.f("pf-filter_BT1"), ANCHOR_RULES)
        FakeWeb.hits = []
        FirewalledWeb.anchor = self.f("pf-filter_BT1")
        self.web = ThreadingHTTPServer(("127.0.0.1", 0), FirewalledWeb)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.dns = FakeDns()
        self.dns.start()
        self.conf = os.path.join(self.plugin, "netlink.conf")
        self.write(self.conf, "\n".join([
            "dns=127.0.0.1:%d" % self.dns.port, "dns_system=0", "route_probe=127.0.0.1",
            "http_port=%d" % self.web.server_address[1], "geo_host=geo.test", "weather_host=wx.test",
            "weather2_host=", "wifi_sources=", "coding_shell=" + os.path.join(self.bin, "coding"),
            "tool_dir=" + self.bin, "coding_timeout=5", ""]))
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
    def test_bluetooth_path_end_to_end(self):
        self.start()
        self.request("path bt-phone")
        lines = self.wait_for("Needs one coding change (PAN).")
        self.assertEqual(lines[0], "iPhone via Bluetooth")
        self.assertEqual(lines[1], ">> Coding: Bluetooth PAN")
        self.assertEqual(lines[11], "coding")                                 # the Change the coding button
        self.assertEqual(self.read(self.f("pan")).strip(), OFF)               # nothing written without Confirm
        self.assertNotIn("setc", self.read(self.f("coding.log")))

        self.request("confirm")
        lines = self.wait_for("Restart the head unit")
        self.assertEqual(lines[12], "undo")
        self.assertEqual(self.read(self.f("pan")).strip(), ON)
        backups = glob.glob(os.path.join(self.plugin, "backups", "coding-*.txt"))
        self.assertEqual(len(backups), 1)
        self.assertIn("PAN_PROFILE = " + OFF, self.read(backups[0]))
        self.assertEqual(self.read(os.path.join(self.plugin, "backups", "pan-before.txt")).strip(), OFF)
        self.assertEqual(stat.S_IMODE(os.stat(backups[0]).st_mode), 0o600)
        self.assertTrue(os.path.exists(os.path.join(self.state, "coding-written")))

        # head unit restart: RAM state is gone, the daemon starts again and picks the path up from setup.conf
        self.stop()
        os.unlink(os.path.join(self.state, "coding-written"))
        self.start()
        lines = self.wait_for("then pair in Mobile devices")
        self.assertEqual(lines[1], "ok Coding: Bluetooth PAN")
        self.assertEqual(lines[2], ">> Connect the iPhone")

        self.write(self.f("ifconfig"), IFCONFIG + PAN_UP)                     # the iPhone pairs: pan0 comes up
        lines = self.wait_for("Done: the internet works", timeout=40)
        self.assertEqual(lines[1:7], ["ok Coding: Bluetooth PAN", "ok Connect the iPhone",
                                      "ok Get an address", "ok Open the firewall",
                                      "ok Check the internet", ""])
        self.assertEqual(self.read(self.f("dhcp.log")).strip(), "-i pan0 -n")
        self.assertEqual(self.read(self.f("pf-filter_BT1")), ANCHOR_RULES + "pass quick on pan0 all\n")

        self.request("reset")
        deadline = time.time() + 10
        while self.read(self.f("pf-filter_BT1")) != ANCHOR_RULES and time.time() < deadline:
            time.sleep(0.2)
        self.assertEqual(self.read(self.f("pf-filter_BT1")), ANCHOR_RULES)    # the anchor as the BT stack had it
        self.wait_for("Choose how the internet")

        self.request("restore-coding")
        self.wait_for("Coding restored: PAN off")
        self.assertEqual(self.read(self.f("pan")).strip(), OFF)

    def test_write_that_does_not_stick_is_rolled_back(self):
        self.write(self.f("nostick"), "")
        self.start()
        self.request("path bt-phone")
        self.wait_for("Needs one coding change (PAN).")
        self.request("confirm")
        self.wait_for("Coding did not take: rolled back")
        self.assertEqual(self.read(self.f("pan")).strip(), OFF)
        log = self.read(self.f("coding.log"))
        self.assertIn("setc PAN_PROFILE=" + ON, log)
        self.assertIn("setc PAN_PROFILE=" + OFF, log)                         # the rollback write
        self.assertFalse(os.path.exists(os.path.join(self.state, "coding-written")))

    def test_hotspot_is_saved_private(self):
        self.start()
        self.request("path wifi")
        self.wait_for("then enter its name, password")
        self.request("hotspot\niPhone Anton\nshort")
        self.wait_for("Hotspot: name 1-32, password 8-63")
        self.request("hotspot\niPhone Anton\nsecret123")
        self.wait_for("ok Enter the hotspot")
        conf = os.path.join(self.plugin, "setup.conf")
        self.assertIn("ssid=iPhone Anton", self.read(conf))
        self.assertEqual(stat.S_IMODE(os.stat(conf).st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
