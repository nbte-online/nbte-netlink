"""NetLink Setup host tests: the step plans of the USB paths (nl_setup.c) and the parsers of the tool output
the daemon reads (coding shell, ifconfig, usb -v, the wpa_supplicant config).

    python3 -m unittest discover -s NetLink/tests        (from apps/)
"""
import os
import re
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
        cases = [("lte-usb",), ("lte-usb", "usb=1"), ("lte-usb", "usb=1", "stack=1"),
                 ("esp-usb", "usb=1", "stack=1", "iface=ecm1", "ip=192.168.7.2", "hotspot=1", "told=1", "checked=1"),
                 ("esp-usb", "usb=1", "stack=1", "iface=ecm1", "ip=192.168.7.2", "hotspot=1", "told=1", "online=1"),
                 ("wifi-stick",), ("wifi-stick", "usb=1"), ("wifi-stick", "usb=1", "stick=failed"),
                 ("wifi-stick", "usb=1", "stack=1")]
        cases += [("wifi-stick", "usb=1", "stack=1", "hotspot=1", "stick=" + word)
                  for word in ("joining", "not-found", "password", "security", "refused", "silent")]
        for case in cases:
            *_, lines = plan(*case)
            self.assertEqual(len(lines), 13, case)
            for line in lines:
                self.assertLessEqual(len(line), COLUMNS, (case, line))

    def test_paths(self):
        import xml.etree.ElementTree as ET
        tree = ET.parse(os.path.join(APP, "res", "NetLink.xml"))
        rows = tree.findall(".//hmiState[@id='840']/components/button")
        self.assertEqual([row.get("text") for row in rows],
                         ["ESP32 via USB", "LTE USB modem", "iPhone Wi-Fi hotspot", "USB Wi-Fi stick",
                          "iPhone via USB (test)"])
        for key in ("wifi", "esp-bt", "bt-phone"):
            self.assertEqual(plan(key), plan("none"))

    def test_iphone_plan(self):
        self.assertIn("Plug in the iPhone", plan("usb-setup")[3][1])
        for i in range(5):
            facts = ["usb=1", f"variant={i}", f"failed={(1 << i) - 1}"]
            act, _, current, rows = plan("usb-setup", *facts)
            self.assertEqual((act, current), (ACT_USB, i + 1))
            self.assertTrue(all(row.startswith("!!") for row in rows[2:i + 2]))
            self.assertTrue(rows[i + 2].startswith(">>"))
            facts.append("iface=ncm0")
            self.assertEqual(plan("usb-setup", *facts)[0], ACT_DHCP)
            facts.append("ip=172.20.10.2")
            self.assertEqual(plan("usb-setup", *facts)[0], ACT_CHECK)
            act, _, current, rows = plan("usb-setup", *facts, "online=1")
            self.assertEqual((act, current), (ACT_NONE, 6))
            self.assertTrue(all(row.startswith("--") for row in rows[i + 3:7]))
        act, _, _, rows = plan("usb-setup", "usb=1", "variant=2", "failed=3", "hold=1")
        self.assertEqual((act, rows[11]), (ACT_NONE, "retry"))
        self.assertIn("Try again", rows[8])
        act, _, _, rows = plan("usb-setup", "usb=1", "variant=4", "failed=31")
        self.assertEqual(act, ACT_NONE)
        self.assertIn("Diag", rows[8])

    def test_lte_plan(self):
        self.assertIn("No USB device", plan("lte-usb")[3][7])
        self.assertEqual(plan("lte-usb", "usb=1")[0], ACT_USB)
        facts = ["usb=1", "stack=1", "iface=ecm0"]
        self.assertEqual(plan("lte-usb", *facts)[0], ACT_FIREWALL)
        self.assertEqual(plan("lte-usb", *facts, "firewall=1")[0], ACT_DHCP)
        self.assertEqual(plan("lte-usb", *facts, "firewall=1", "ip=192.168.8.100")[0], ACT_CHECK)

    def test_hilink_xml(self):
        def line(sim, bars, code):
            state = (f"<SimStatus>{sim}</SimStatus><SignalIcon>{bars}</SignalIcon>"
                     f"<ConnectionStatus>{code}</ConnectionStatus>")
            return setup_host("lte", state, "<FullName>Orange</FullName>").strip()
        self.assertEqual(line(1, 4, 901), "LTE: connected, signal 4/5, Orange")
        self.assertIn("connecting", line(1, 2, 900))
        self.assertIn("disconnected", line(1, 5, 902))
        self.assertIn("no SIM", line(0, 0, 902))
        self.assertIn("PIN required", line(2, 0, 902))
        self.assertIn("no signal", line(1, 0, 902))
        self.assertIn("unavailable", setup_host("lte", "<SimStatus>1", ""))

    def test_esp_usb_order(self):
        self.assertEqual(plan("esp-usb")[:3], (ACT_NONE, 0, 0))
        self.assertEqual(plan("esp-usb", "usb=1")[0], ACT_USB)
        self.assertEqual(plan("esp-usb", "usb=1", "stack=1", "iface=ecm1")[0], ACT_DHCP)
        self.assertEqual(plan("esp-usb", "usb=1", "stack=1", "iface=ecm1", "ip=192.168.7.2")[2], 3)   # hotspot
        self.assertEqual(plan("esp-usb", "usb=1", "stack=1", "ip=192.168.7.2", "hotspot=1")[0], ACT_TELL)
        self.assertEqual(plan("esp-usb", "usb=1", "stack=1", "ip=192.168.7.2", "hotspot=1", "told=1")[0], ACT_CHECK)

    def test_wifi_stick_order(self):
        self.assertEqual(plan("wifi-stick")[:3], (ACT_NONE, 0, 0))
        self.assertEqual(plan("wifi-stick", "usb=1")[0], ACT_USB)
        ready = ("wifi-stick", "usb=1", "stack=1")
        self.assertEqual(plan(*ready)[2], 2)                                                        # hotspot
        self.assertEqual(plan(*ready, "hotspot=1", "stick=joining")[:3], (ACT_NONE, 0, 3))
        self.assertEqual(plan(*ready, "hotspot=1", "joined=1", "iface=tun0")[0], ACT_DHCP)
        self.assertEqual(plan(*ready, "hotspot=1", "joined=1", "iface=tun0", "ip=172.20.10.5")[0], ACT_CHECK)

    def test_wifi_stick_says_what_is_wrong(self):
        said = {"not-found": "not seen", "password": "Wrong password", "security": "Maximize", "refused": "not answer",
                "silent": "not answer", "joining": "Joining"}
        for word, text in said.items():
            _, _, _, user, lines = plan_user("wifi-stick", "usb=1", "stack=1", "hotspot=1", "stick=" + word)
            self.assertIn(text, lines[7])
            self.assertEqual(user, USER_HOTSPOT)                    # every one of them can be another hotspot
        self.assertIn("does not start", plan("wifi-stick", "usb=1", "stick=failed")[3][7])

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
        waiting = self.file("wcl0: flags=8843<UP> mtu 1500\n\tinet 0.0.0.0 netmask 0xff000000 broadcast 0.0.0.0\n")
        self.assertEqual(setup_host("ifconfig", waiting, "wcl0").strip(), "wcl0 -")

    def test_iphone_descriptors(self):
        sample = USB_EMULATOR + """Device Address             : 4
Class                      : 0x00
Vendor                     : 0x05ac (Apple Inc.)
Product                    : 0x12a8 (iPhone)
Serial Number              : OMIT-ME
  Interface Number         : 0
    Class                  : 0x02 (Communication)
    Subclass               : 0x0d
    Protocol               : 0x00
  Interface Number         : 1
    Class                  : 0x02
    SubClass               : 0x06
    Protocol               : 0x00
  Interface Number         : 2
    Class                  : 0xff
    Subclass               : 0xfd
    Protocol               : 0x01
Device Address             : 5
  Interface Number         : 0
    Class                  : 0x03
    Subclass               : 0x01
    Protocol               : 0x02
"""
        self.assertEqual(setup_host("iphone", self.file(sample)).strip(), "12a8 02/0d/00 02/06/00 ff/fd/01")
        for bad in (sample.replace("12a8", "12b0"), sample.replace("05ac", "1234")):
            self.assertEqual(setup_host("iphone", self.file(bad)).strip(), "0000")

    def test_usb_finds_the_network_device(self):
        path = self.file(USB_EMULATOR)
        self.assertEqual(setup_host("usb", path).strip(), "0 1")
        self.assertEqual(setup_host("usb", path, "0:1").strip(), "none")
        self.assertEqual(setup_host("usb", path, "1:1").strip(), "0 1")        # same address on another bus

    def test_usb_espressif_vendor(self):
        text = USB_EMULATOR + "Device Address             : 3\nVendor                     : 0x303a (Espressif)\n" \
                              "Class                      : 0x00 (Independent per interface)\n"
        self.assertEqual(setup_host("usb", self.file(text), "0:1").strip(), "0 3")

    def test_lte_stick_in_the_port(self):
        def plugged(text):
            return setup_host("lteplug", self.file(text)).strip()
        self.assertEqual(plugged(USB_EMULATOR), "0")
        self.assertEqual(plugged("USB 0\nDevice Address : 3\nVendor : 0x12d1\nProduct : 0x14db\n"), "1")
        self.assertEqual(plugged("USB 0\nDevice Address : 3\nVendor : 0x12d1\nProduct : 0x1f01\n"), "2")
        self.assertEqual(plugged("USB 0\nDevice Address : 3\nVendor : 0x05ac (Apple)\nProduct : 0x12a8\n"), "0")
        self.assertEqual(plugged("USB 0\nDevice Address : 3\nVendor : 0x303a\nClass : 0x02\nSubclass : 0x06\n"), "0")

    def test_usb_list_for_the_log(self):
        text = "USB 0 (XHCI)\nDevice Address : 1\nClass : 0x09 (Hub)\nVendor : 0x0424\nUSB 1 (EHCI)\n" \
               "Device Address : 2\nVendor : 0x3566 (Mobile)\nProduct : 0x2001 (Mobile)\nSerial Number : OMIT-ME\n" \
               "Class : 0x00\n  Class : 0x02\n"
        self.assertEqual(setup_host("usblist", self.file(text)).strip(), "1:2 3566:2001 class 00")
        self.assertEqual(setup_host("usblist", self.file("USB 0\nUSB 1\n")).strip(), "nothing")

    def test_wifi_stick_is_every_device_of_the_driver(self):
        with open(os.path.join(APP, "wifi", "vendor", "rtw88", "rtw8822bu.c")) as source:
            known = re.findall(r"INTERFACE_INFO\((\w+), 0x(\w{4})", source.read())
        self.assertGreater(len(known), 30)
        one = "USB 0 (EHCI)\n\nDevice Address             : 3\nVendor                     : 0x%s\n" \
              "Product                    : 0x%s\nClass                      : 0x00\n"
        for vendor, product in known:
            vendor = "0bda" if "REALTEK" in vendor else vendor[2:].lower()
            self.assertEqual(setup_host("stick", self.file(one % (vendor, product))).strip(),
                             "%s %s" % (vendor, product.lower()))
        self.assertEqual(setup_host("stick", self.file(one % ("2357", "0120"))).strip(), "none")
        self.assertEqual(setup_host("stick", self.file(USB_EMULATOR)).strip(), "none")

    def test_wifi_stick_lease(self):
        self.assertEqual(setup_host("lease", "172.20.10.5 172.20.10.1 255.255.255.240\n").strip(),
                         "172.20.10.5/172.20.10.1/255.255.255.240")
        for bad in ("", "172.20.10.5", "172.20.10.5 172.20.10.1 255.255.255.240 1.1.1.1", "1.2.3.4.5 1.2.3.4 1.2.3.4",
                    "172.20.10.5;reboot 172.20.10.1 255.255.255.240", "1234567890123456 1.2.3.4 1.2.3.4"):
            self.assertEqual(setup_host("lease", bad).strip(), "none", bad)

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

    def test_packet_with_lost_bytes(self):
        packet = bytes.fromhex("4500001c000100004011fd0eac140a03c0a80702") + b"payload!"
        self.assertEqual(setup_host("whole", packet.hex()).strip(), "1")
        for at in range(len(packet)):                                  # one byte lost anywhere
            self.assertEqual(setup_host("whole", (packet[:at] + packet[at + 1:]).hex()).strip(), "0", at)
        self.assertEqual(setup_host("whole", (packet + packet).hex()).strip(), "0")    # two frames run together
        self.assertEqual(setup_host("whole", ("55" + packet.hex()[2:])).strip(), "0")
        self.assertEqual(setup_host("whole", "").strip(), "0")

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

    def test_coding_ready(self):
        for text, want in (("SysetShell> getstate\n#STATE: FullyOperable\n", "1"), ("#STATE: ReadOnly\n", "0"),
                           ("#STATE: Unloaded\n", "0"), ("unknown command\n", "-1")):
            self.assertEqual(setup_host("coding-ready", self.file(text)).strip(), want, text)

    def test_coding_stored(self):
        """The shell prints the change numbers in hex and glues the second answer to the first one."""
        unknown, done, late, refused = range(4)
        pending, last = "#STORED\n#PENDING CHANGE_ID=", "#LAST STORED CHANGE_ID="
        wait = "Store will be executed only in 'FullyOperable' state.\n"
        for text, was_pending, before, want in (
                (pending + "0x1a" + last + "0x1a\n", -1, 0x19, (done, 0x1a, 0x1a)),
                (pending + "0x1a" + last + "0x19\n", -1, 0x19, (late, 0x1a, 0x19)),
                (last + "0x1a\n", 0x1a, 0x19, (done, -1, 0x1a)),
                (pending + "0x0a" + wait, -1, 9, (refused, 0x0a, -1)),
                (pending + "0x19" + last + "0x19\n", -1, 0x19, (late, 0x19, 0x19)),    # still the previous change
                (pending + "INVALID" + last + "INVALID\n", -1, -1, (unknown, -1, -1)),
                ("", -1, -1, (unknown, -1, -1))):
            out = setup_host("coding-stored", self.file(text), str(was_pending), str(before))
            self.assertEqual(tuple(int(n) for n in out.split()), want, text)

    def test_wifi_coding_plan(self):
        for facts, action, user, hint in (
                ((), ACT_READ, USER_NONE, "Reading the coding"),
                (("coding_error=1",), ACT_READ, USER_RETRY, "Could not read"),
                (("pan=0",), ACT_NONE, USER_CODING, "Needs one coding change"),
                (("pan=0", "lost=1"), ACT_NONE, USER_CODING, "dropped the change"),
                (("pan=0", "confirmed"), ACT_WRITE, USER_NONE, "Writing the coding"),
                (("pan=0", "confirmed", "wait=1"), ACT_WRITE, USER_NONE, "still starting"),
                (("pan=1",), ACT_NONE, USER_NONE, "waiting for the Wi-Fi"),
                (("pan=1", "written=1"), ACT_NONE, USER_NONE, "Coded. Restart"),
                (("pan=1", "written=1", "unsure=1"), ACT_NONE, USER_NONE, "did not confirm"),
                (("pan=1", "written=1", "undone=1"), ACT_NONE, USER_NONE, "Change undone"),
                (("iface=wcl0",), ACT_NONE, USER_HOTSPOT, "")):
            got, _, _, asked, lines = plan_user("wifi-client", *facts)
            self.assertEqual((got, asked), (action, user), facts)
            self.assertIn(hint, "\n".join(lines))
            for line in lines:
                self.assertLessEqual(len(line), COLUMNS, (facts, line))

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

    def test_hotspot_ok(self):
        def ok(name, password):
            return setup_host("hotspot-ok", name, password).strip() == "1"
        self.assertTrue(ok("My iPhone", "secret123"))
        self.assertTrue(ok('a"b', "secret123"))              # the name goes to wpa_supplicant in hex
        self.assertTrue(ok("\u0410\u0456\u0444\u043e\u043d", "secret123"))
        self.assertFalse(ok("x", "short"))
        self.assertFalse(ok("", "secret123"))
        self.assertFalse(ok("x" * 33, "secret123"))
        self.assertFalse(ok("a\nb", "secret123"))


if __name__ == "__main__":
    unittest.main()
