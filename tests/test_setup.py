"""NetLink Setup host tests: the step plans of the four internet paths (nl_setup.c) and the parsers of the tool output
the daemon reads (coding shell, ifconfig, usb -v, the wpa_supplicant config).

    python3 -m unittest discover -s NetLink/tests        (from apps/)
"""
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
SETUP = os.path.join(APP, "build", "setup_host")

ACT_NONE, ACT_READ, ACT_WRITE, ACT_USB, ACT_TELL, ACT_JOIN, ACT_DHCP, ACT_FIREWALL, ACT_CHECK = range(9)
COLUMNS = 33        # a stock label row shows 33 characters

USB_EMULATOR = """USB 0 (EHCI) v1.10, v1.01 DDK, v1.01 HCD
Device Address             : 1
Upstream Host Controller   : 0
Upstream Device Address    : 0
Vendor                     : 0x0525 (QEMU)
Product                    : 0xa4a1 (CDC/QEMU USB Network Device)
Class                      : 0x02 (Communication)
Subclass                   : 0x00
Device Address             : 2
Upstream Device Address    : 0
Vendor                     : 0x46f4 (QEMU)
Class                      : 0x00 (Independent per interface)
"""

IFCONFIG = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 33192
	inet 127.0.0.1 netmask 0xff000000
uap0: flags=8843<UP,BROADCAST,RUNNING,SIMPLEX,MULTICAST> mtu 1500
	inet 172.16.224.1 netmask 0xffffff00 broadcast 172.16.224.255
pan0: flags=8843<UP,BROADCAST,RUNNING,SIMPLEX,MULTICAST> mtu 1500
	inet 172.20.10.4 netmask 0xfffffff0 broadcast 172.20.10.15
ecm0: flags=8a43<UP,BROADCAST,RUNNING,ALLMULTI,SIMPLEX,MULTICAST> mtu 1500
	inet 160.48.199.225 netmask 0xffffff00
ecm1: flags=8802<BROADCAST,SIMPLEX,MULTICAST> mtu 1500
"""

PIDIN = """     pid Arguments
  122899 /bin/io-pkt-v6-hc -S -ptcpip stacksize=16384 -ppf-v6
  565276 /bin/io-pkt-v4-hc -i1 -S -d /lib/devnp-ecm.so path=/dev/io-usb/io-usb,busnum=0,devnum=1 -ptcpip prefix=/idrive
     901 dhcp.client -i pan0 -n
     902 dhcp.client -i ecm0 -n
"""


def setup_host(*args):
    return subprocess.run([SETUP, *map(str, args)], check=True, capture_output=True, text=True).stdout


def plan(path, *facts):
    """(action, needs_confirm, current, screen lines); plan_user() gives the user action too"""
    action, confirm, current, _, lines = plan_user(path, *facts)
    return action, confirm, current, lines


def plan_user(path, *facts):
    head, *lines = setup_host("plan", path, *facts).split("\n")
    words = head.split()
    return int(words[1]), int(words[3]), int(words[5]), int(words[7]), lines[:-1]


USER_NONE, USER_CODING, USER_HOTSPOT, USER_RETRY = range(4)
HEADING, BUTTON, UNDO = 10, 11, 12      # screen lines after the hints and the status


def setUpModule():
    subprocess.run([os.path.join(APP, "build.sh"), "--host-only"], check=True, stdout=subprocess.DEVNULL)


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nl-setup-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def file(self, text):
        path = os.path.join(self.tmp, "out-%d.txt" % len(os.listdir(self.tmp)))
        with open(path, "w") as f:
            f.write(text)
        return path


class PlanTests(unittest.TestCase):
    def test_screen_rows_fit_the_label_width(self):
        cases = [("bt-phone",), ("bt-phone", "pan=0"), ("bt-phone", "pan=1", "written=1"), ("esp-bt", "pan=1"),
                 ("bt-phone", "coding_error=1"), ("wifi",), ("wifi", "hotspot=1"),
                 ("wifi", "hotspot=1", "joined=1", "iface=wlan0", "ip=172.20.10.3", "checked=1"),
                 ("esp-usb", "usb=1", "stack=1", "iface=ecm1", "ip=192.168.7.2", "hotspot=1", "told=1", "checked=1"),
                 ("esp-usb", "usb=1", "stack=1", "iface=ecm1", "ip=192.168.7.2", "hotspot=1", "told=1", "online=1")]
        for case in cases:
            *_, lines = plan(*case)
            self.assertEqual(len(lines), 13, case)
            for line in lines:
                self.assertLessEqual(len(line), COLUMNS, (case, line))

    def test_bluetooth_reads_the_coding_first(self):
        action, confirm, current, user, lines = plan_user("bt-phone")
        self.assertEqual((action, confirm, current, user), (ACT_READ, 0, 0, USER_NONE))
        self.assertEqual(lines[0], "iPhone via Bluetooth")
        self.assertEqual(lines[1], ">> Coding: Bluetooth PAN")
        self.assertEqual(lines[HEADING], "Step 1/5: Coding: Bluetooth PAN")
        self.assertEqual(lines[BUTTON], "")

    def test_coding_read_error_offers_try_again(self):
        _, _, _, user, lines = plan_user("bt-phone", "coding_error=1")
        self.assertEqual(user, USER_RETRY)
        self.assertEqual(lines[BUTTON], "retry")

    def test_coding_is_written_only_after_the_users_yes(self):
        action, confirm, _, user, lines = plan_user("bt-phone", "pan=0")
        self.assertEqual((action, confirm, user), (ACT_NONE, 1, USER_CODING))
        self.assertEqual(lines[BUTTON], "coding")
        self.assertIn("can be undone", lines[8])
        action, confirm, _, user, _ = plan_user("bt-phone", "pan=0", "confirmed")
        self.assertEqual((action, confirm, user), (ACT_WRITE, 1, USER_NONE))

    def test_after_the_write_it_asks_for_a_restart(self):
        action, _, current, lines = plan("bt-phone", "pan=1", "written=1", "backup=1")
        self.assertEqual((action, current), (ACT_NONE, 0))
        self.assertIn("Restart the head unit", lines[7])
        self.assertIn("volume knob", lines[8])
        self.assertEqual(lines[UNDO], "undo")

    def test_bluetooth_walks_to_internet(self):
        _, _, current, lines = plan("bt-phone", "pan=1")
        self.assertEqual(current, 1)                                                   # waiting for pan0
        self.assertEqual(lines[HEADING], "Step 2/5: Connect the iPhone")
        self.assertIn("pair in Mobile devices", lines[8])
        self.assertEqual(plan("bt-phone", "pan=1", "iface=pan0")[0], ACT_DHCP)
        self.assertEqual(plan("bt-phone", "pan=1", "iface=pan0", "ip=172.20.10.4")[0], ACT_FIREWALL)
        action, _, _, lines = plan("bt-phone", "pan=1", "iface=pan0", "ip=172.20.10.4", "firewall=1")
        self.assertEqual(action, ACT_CHECK)
        self.assertEqual(lines[5], ">> Check the internet")
        action, _, current, lines = plan("bt-phone", "pan=1", "iface=pan0", "ip=172.20.10.4", "online=1")
        self.assertEqual((action, current), (ACT_NONE, 5))
        self.assertEqual([l[:2] for l in lines[1:6]], ["ok"] * 5)
        self.assertEqual(lines[HEADING], "Done: the internet works")
        self.assertEqual(lines[UNDO], "")

    def test_esp_bluetooth_names_the_esp(self):
        lines = plan("esp-bt", "pan=1")[3]
        self.assertEqual(lines[2], ">> Connect the ESP32")
        self.assertIn("NBTE-Link", lines[7])

    def test_wifi_needs_the_hotspot_then_joins(self):
        action, _, _, user, lines = plan_user("wifi")
        self.assertEqual((action, user), (ACT_NONE, USER_HOTSPOT))
        self.assertIn("hotspot", lines[7])
        self.assertEqual(lines[BUTTON], "hotspot")
        action, _, _, user, _ = plan_user("wifi", "hotspot=1")
        self.assertEqual((action, user), (ACT_JOIN, USER_HOTSPOT))                     # a wrong password can be fixed
        self.assertEqual(plan("wifi", "hotspot=1", "joined=1", "iface=wlan0")[0], ACT_DHCP)

    def test_esp_usb_order(self):
        self.assertEqual(plan("esp-usb")[:3], (ACT_NONE, 0, 0))
        self.assertEqual(plan("esp-usb", "usb=1")[0], ACT_USB)
        self.assertEqual(plan("esp-usb", "usb=1", "stack=1", "iface=ecm1")[0], ACT_DHCP)
        self.assertEqual(plan("esp-usb", "usb=1", "stack=1", "iface=ecm1", "ip=192.168.7.2")[2], 3)   # hotspot
        self.assertEqual(plan("esp-usb", "usb=1", "stack=1", "ip=192.168.7.2", "hotspot=1")[0], ACT_TELL)
        self.assertEqual(plan("esp-usb", "usb=1", "stack=1", "ip=192.168.7.2", "hotspot=1", "told=1")[0], ACT_CHECK)

    def test_failed_check_says_why_and_offers_try_again(self):
        _, _, _, user, lines = plan_user("esp-usb", "usb=1", "stack=1", "ip=192.168.7.2", "hotspot=1", "told=1",
                                         "checked=1")
        self.assertIn("no internet", lines[7])
        self.assertEqual(user, USER_RETRY)

    def test_no_path(self):
        action, _, current, lines = plan("none")
        self.assertEqual((action, current), (ACT_NONE, 0))
        self.assertEqual(lines[0], "No setup")
        self.assertEqual(lines[HEADING], "No path chosen")


class CodingTests(Tmp):
    def test_scan_names_for_the_hotspot_list(self):
        reply = "ok scan 5: My iPhone (-48) | Home (5G) (-80) | My iPhone (-90) |  (-60) | Cafe Wi-Fi (-91)\n"
        self.assertEqual(setup_host("scan", reply).splitlines(), ["My iPhone", "Home (5G)", "Cafe Wi-Fi"])
        self.assertEqual(setup_host("scan", "ok scan 0:"), "")
        self.assertEqual(setup_host("scan", "err scan failed"), "")
        many = "ok scan 9:" + " |".join(" n%d (-%d)" % (i, 40 + i) for i in range(9))
        self.assertEqual(len(setup_host("scan", many).splitlines()), 6)

    def test_value_forms(self):
        cases = {
            "syset:> getc PAN_PROFILE\nPAN_PROFILE = va_PAN_PROFILE_nicht_aktiv\nsyset:>": "0",
            "PAN_PROFILE=va_PAN_PROFILE\n": "1",
            "PAN_PROFILE: 0x01\n": "1",
            "PAN_PROFILE : 0x00 (nicht_aktiv)\n": "0",
            "DUN_PROFILE=aktiv\nPAN_PROFILE=0\n": "0",
            "syset:> getc PAN_PROFILE\nERROR unknown\n": "-1",
        }
        for text, want in cases.items():
            self.assertEqual(setup_host("coding", self.file(text), "PAN_PROFILE").split(" ")[0], want, text)

    def test_raw_value_is_kept(self):
        out = setup_host("coding", self.file("PAN_PROFILE = va_PAN_PROFILE_nicht_aktiv\n"), "PAN_PROFILE")
        self.assertEqual(out.strip(), "0 va_PAN_PROFILE_nicht_aktiv")

    def test_other_parameter_is_not_taken(self):
        text = "TELEMATIC_PAN_PROFILE_X=1\nXPAN_PROFILE=1\n"
        self.assertEqual(setup_host("coding", self.file(text), "PAN_PROFILE").strip(), "-1")

    def test_on_value_from_the_list(self):
        listing = ("syset:> caflist TELEFON_TELEMATIK_ONLINE.*\nTELEFON_TELEMATIK_ONLINE.PAN_PROFILE\n"
                   "  va_PAN_PROFILE_nicht_aktiv (0x00)\n  va_PAN_PROFILE (0x01)\n")
        self.assertEqual(setup_host("coding-on", self.file(listing), "PAN_PROFILE").strip(), "va_PAN_PROFILE")
        self.assertEqual(setup_host("coding-on", self.file("values: nicht_aktiv, aktiv\n"), "PAN_PROFILE").strip(),
                         "aktiv")
        self.assertEqual(setup_host("coding-on", self.file("PAN_PROFILE\n0x00\n"), "PAN_PROFILE").strip(), "none")

    def test_on_from_off(self):
        self.assertEqual(setup_host("on-from-off", "va_PAN_PROFILE_nicht_aktiv").strip(), "va_PAN_PROFILE")
        self.assertEqual(setup_host("on-from-off", "0x00").strip(), "none")


class ToolOutputTests(Tmp):
    def test_ifconfig(self):
        path = self.file(IFCONFIG)
        self.assertEqual(setup_host("ifconfig", path, "pan").strip(), "pan0 172.20.10.4")
        self.assertEqual(setup_host("ifconfig", path, "ecm", "ecm0").strip(), "ecm1 -")
        self.assertEqual(setup_host("ifconfig", path, "wlan").strip(), "none")

    def test_usb_finds_the_network_device(self):
        path = self.file(USB_EMULATOR)
        self.assertEqual(setup_host("usb", path).strip(), "0 1")
        self.assertEqual(setup_host("usb", path, "0:1").strip(), "none")
        self.assertEqual(setup_host("usb", path, "1:1").strip(), "0 1")        # same address on another bus

    def test_usb_espressif_vendor(self):
        text = USB_EMULATOR + "Device Address             : 3\nVendor                     : 0x303a (Espressif)\n" \
                              "Class                      : 0x00 (Independent per interface)\n"
        self.assertEqual(setup_host("usb", self.file(text), "0:1").strip(), "0 3")

    def test_usb_serial_bridge(self):
        cp2102 = USB_EMULATOR + "Device Address             : 2\nVendor                     : 0x10c4 (Silicon Labs)\n" \
                                "Product                    : 0xea60 (CP2102 USB to UART Bridge Controller)\n" \
                                "Class                      : 0x00 (Independent per interface)\n"
        self.assertEqual(setup_host("serial", self.file(cp2102)).strip(), "10c4 ea60")
        self.assertEqual(setup_host("serial", self.file(USB_EMULATOR)).strip(), "none")
        # the vendor of one device and the product of the next do not mix
        mixed = "Device Address : 1\nVendor : 0x10c4\nDevice Address : 2\nVendor : 0x0525\nProduct : 0xa4a1\n"
        self.assertEqual(setup_host("serial", self.file(mixed)).strip(), "none")
        ch340 = "Device Address : 4\nVendor : 0x1a86 (QinHeng)\nProduct : 0x7523\n"
        self.assertEqual(setup_host("serial", self.file(ch340)).strip(), "1a86 7523")

    def test_slip_round_trip(self):
        enc, dec = setup_host("slip", "P", "45c0dbdd00").split("\n")[:2]
        self.assertEqual(enc, "c050" + "45" + "dbdc" + "dbdd" + "dd" + "00" + "c0")
        self.assertEqual(dec, "P 45c0dbdd00")
        enc, dec = setup_host("slip", "C", "").split("\n")[:2]
        self.assertEqual((enc, dec), ("c043c0", "C "))

    def test_esp_reply(self):
        def signed(t):
            x = 0
            for b in t.encode():
                x ^= b
            return "%s *%02X" % (t, x)
        st = signed("ok nbt_esp32 1.1.0 wifi=up ssid=iPhone ip=172.20.10.3")
        self.assertEqual(setup_host("reply", st).strip(), "ok esp-status ok nbt_esp32 1.1.0 wifi=up ssid=iPhone ip=172.20.10.3")
        self.assertTrue(setup_host("reply", signed("ok scan 1: Home (-60)")).startswith("ok esp-scan "))
        self.assertTrue(setup_host("reply", signed("ok wifi set, connecting to X")).startswith("ok esp-reply "))
        self.assertTrue(setup_host("reply", "ok wifi set *00").startswith("bad "))
        self.assertTrue(setup_host("reply", "ok wifi set").startswith("bad "))

    def test_coding_sysetshellevo_block(self):
        # getc PAN_PROFILE on the car (sysetshellevo, NBT Evo ID6)
        text = ("SysetShell> getc PAN_PROFILE\n"
                "  NAME: TELEFON_TELEMATIK_ONLINE\n"
                "  ADDR: 0x0d\n"
                "  FUNC: PAN_PROFILE\n"
                " MODIF: OK\n"
                "  SIZE: 0x01\n"
                " VALUE: NICHT_AKTIV\n"
                "SysetShell> exit\n")
        path = self.file(text)
        self.assertEqual(setup_host("coding", path, "PAN_PROFILE").strip(), "0 NICHT_AKTIV")
        self.assertEqual(setup_host("coding-group", path, "PAN_PROFILE").strip(), "TELEFON_TELEMATIK_ONLINE")
        on = self.file(text.replace("NICHT_AKTIV", "AKTIV"))
        self.assertEqual(setup_host("coding", on, "PAN_PROFILE").strip(), "1 AKTIV")
        # another parameter's block does not count
        other = self.file(text.replace("FUNC: PAN_PROFILE", "FUNC: PAN_PROFILE_X"))
        self.assertEqual(setup_host("coding-group", other, "PAN_PROFILE").strip(), "none")

    def test_coding_caflist_on_value(self):
        text = ("TELEFON_TELEMATIK_ONLINE.PAN_PROFILE.NICHT_AKTIV=0x00\n"
                "TELEFON_TELEMATIK_ONLINE.PAN_PROFILE.AKTIV=0x01\n")
        self.assertEqual(setup_host("coding-on", self.file(text), "PAN_PROFILE").strip(), "AKTIV")

    def test_pidin(self):
        path = self.file(PIDIN)
        self.assertEqual(setup_host("busy", path).split(), ["0:1"])
        self.assertEqual(setup_host("pids", path, "dhcp.client", "-i pan0").split(), ["901"])
        self.assertEqual(setup_host("pids", path, "io-pkt").split(), ["122899", "565276"])

    def test_pf_rule(self):
        rules = "pass quick on uap0 proto udp all\npass quick on pan0 all flags S/SA keep state\n"
        self.assertEqual(setup_host("pf", self.file(rules), "pan0").strip(), "1")
        self.assertEqual(setup_host("pf", self.file("pass quick on pan0\n"), "pan0").strip(), "1")
        self.assertEqual(setup_host("pf", self.file(rules), "pan1").strip(), "0")
        self.assertEqual(setup_host("pf", self.file("block quick on pan0 all\n"), "pan0").strip(), "0")

    def test_pf_rules_only(self):
        dump = ("No ALTQ support in kernel\nALTQ related functions disabled\n"
                "pass quick on uap0 proto udp from any to any port = 67\nblock drop in on pan0 all\n\n")
        self.assertEqual(setup_host("pf-rules", self.file(dump)),
                         "pass quick on uap0 proto udp from any to any port = 67\nblock drop in on pan0 all\n")
        self.assertEqual(setup_host("pf-rules", self.file("No ALTQ support in kernel\n")), "")

    def test_form_encode(self):
        self.assertEqual(setup_host("form", "My iPhone").strip(), "My+iPhone")
        self.assertEqual(setup_host("form", "p&s=w%d").strip(), "p%26s%3Dw%25d")
        self.assertEqual(setup_host("form", "\u0410").strip(), "%D0%90")
        self.assertEqual(setup_host("form", "&" * 30).strip(), "-1")

    def test_speller_text(self):
        # the Parcels as the emulator's HMI sent them: a letter, the delete key, the OK result
        self.assertEqual(setup_host("speller", "02cc0001004e").strip(), "N")
        self.assertEqual(setup_host("speller", "02cc000300640065006c").strip(), "del")
        self.assertEqual(setup_host("speller", "02cd0001004e").strip(), "N")
        self.assertEqual(setup_host("speller", "02cd000204100456").strip(), "\u0410\u0456")    # Cyrillic
        self.assertEqual(setup_host("speller", "02cd0002d83dde00").strip(), "\U0001F600")      # surrogate pair
        self.assertEqual(setup_host("speller", "02cd0000").strip(), "")
        self.assertEqual(setup_host("speller", "02cd0002004e").strip(), "-1")                  # count too big
        self.assertEqual(setup_host("speller", "02cd0001dc00").strip(), "-1")                  # lone low surrogate
        self.assertEqual(setup_host("speller", "02cd" + "0010" + "0041" * 16).strip(), "-1")    # does not fit

    def test_wpa_conf(self):
        out = setup_host("wpa", "My iPhone", "secret123")
        self.assertIn('ssid="My iPhone"', out)
        self.assertIn('psk="secret123"', out)
        self.assertEqual(setup_host("wpa", "x", "short").strip(), "-1")
        self.assertEqual(setup_host("wpa", 'a"b', "secret123").strip(), "-1")


if __name__ == "__main__":
    unittest.main()
