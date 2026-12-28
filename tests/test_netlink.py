"""NetLink host tests: the tiny JSON parser, DNS packets, HTTP parsing, NMEA, the screen text format, and the whole
daemon (netlink-host once / serve / stop) against a local fake DNS server and a fake HTTP server (no internet needed).

    python3 -m unittest discover -s NetLink/tests        (from apps/)
"""
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
BUILD = os.path.join(APP, "build")
CORE = os.path.join(BUILD, "core_host")
DAEMON = os.path.join(BUILD, "netlink-host")


def setUpModule():
    subprocess.run([os.path.join(APP, "build.sh"), "--host-only"], check=True, stdout=subprocess.DEVNULL)


def core(*args):
    return subprocess.run([CORE, *map(str, args)], check=True, capture_output=True, text=True).stdout


class Buttons(unittest.TestCase):
    """0.5.5-0.5.7 drew "iPhone Wi-Fi hotspot" but registered no handler: the screen opened on the previous path."""

    def test_every_button_of_the_screens_has_a_handler(self):
        with open(os.path.join(APP, "res", "NetLink.xml"), encoding="utf-8") as f:
            buttons = {int(n) for n in re.findall(r'<raAction id="(\d+)"', f.read())}
        with open(os.path.join(APP, "src", "netlink_app.cpp"), encoding="utf-8") as f:
            code = f.read()
        numbers = {name: int(value) for name, value in re.findall(r"\b(k\w+) = (\d+)", code)}
        handled = set()
        for index, action in re.findall(r"^(.*)addAction\(self, ([^,]+),", code, re.M):
            if action.startswith("kPickAction0"):
                handled |= {numbers["kPickAction0"] + i for i in range(6)}
            elif action == "kPaths[i].action":
                self.assertIn("i < sizeof kPaths / sizeof kPaths[0]", index)
                table = code[code.index("kPaths[] = {"):]
                handled |= {int(n) for n in re.findall(r"\{(\d+), \"", table[:table.index(";")])}
            else:
                handled.add(numbers.get(action))
        self.assertEqual(buttons - handled, set())


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nl-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def file(self, name, data):
        p = os.path.join(self.tmp, name)
        with open(p, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode())
        return p


OPEN_METEO = {
    "latitude": 50.45, "longitude": 30.52, "utc_offset_seconds": 7200, "timezone": "Europe/Kyiv",
    "current_units": {"temperature_2m": "°C"},
    "current": {"time": "2026-12-03T04:45", "temperature_2m": -5.43, "relative_humidity_2m": 93,
                "weather_code": 3, "wind_speed_10m": 7.2, "is_day": 0},
}
IP_API = {"status": "success", "country": "Ukraine", "countryCode": "UA", "city": "Kyiv",
          "lat": 50.4501, "lon": 30.5234, "query": "203.0.113.7"}


class JsonTests(Tmp):
    def test_open_meteo_current(self):
        p = self.file("w.json", json.dumps(OPEN_METEO))
        self.assertEqual(core("json-fixed", p, "current.temperature_2m", 1).strip(), "-54")
        self.assertEqual(core("json-fixed", p, "current.relative_humidity_2m", 0).strip(), "93")
        self.assertEqual(core("json-fixed", p, "current.weather_code", 0).strip(), "3")
        self.assertEqual(core("json-fixed", p, "utc_offset_seconds", 0).strip(), "7200")
        self.assertEqual(core("json-str", p, "current_units.temperature_2m").strip(), "°C")
        self.assertEqual(core("json-fixed", p, "current.nope", 1).strip(), "none")
        self.assertEqual(core("json-fixed", p, "timezone", 1).strip(), "none")   # a string is not a number

    def test_ip_api(self):
        p = self.file("ip.json", json.dumps(IP_API))
        self.assertEqual(core("json-str", p, "city").strip(), "Kyiv")
        self.assertEqual(core("json-str", p, "query").strip(), "203.0.113.7")
        self.assertEqual(core("json-fixed", p, "lat", 4).strip(), "504501")
        self.assertEqual(core("json-fixed", p, "lon", 4).strip(), "305234")

    def test_nesting_escapes_and_rounding(self):
        doc = '{"a": [1, {"x": "}"}, "s\\"q"], "b": {"c": {"d": "A\\u00e9\\n"}}, "n": -0.05, "e": 1.5e2, "q": "12.5"}'
        p = self.file("n.json", doc)
        self.assertEqual(core("json-str", p, "b.c.d"), "A\u00e9 \n")   # control chars -> space (one screen line)
        self.assertEqual(core("json-fixed", p, "n", 1).strip(), "-1")        # rounds half away from zero
        self.assertEqual(core("json-fixed", p, "q", 0).strip(), "13")        # quoted number accepted
        self.assertEqual(core("json-fixed", p, "a", 0).strip(), "none")
        self.assertEqual(core("json-str", self.file("bad.json", '{"a": "unterminated'), "a").strip(), "none")


def dns_answer(qid, name, ip, cname=None, rcode=0, compress=True):
    q = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    hdr = struct.pack(">HHHHHH", qid, 0x8180 | rcode, 1, 0 if rcode else (2 if cname else 1), 0, 0)
    body = q + struct.pack(">HH", 1, 1)
    if rcode:
        return hdr + body
    ans = b""
    owner = b"\xc0\x0c" if compress else q
    if cname:
        cn = b"".join(bytes([len(p)]) + p.encode() for p in cname.split(".")) + b"\0"
        ans += owner + struct.pack(">HHIH", 5, 1, 60, len(cn)) + cn
        owner = b"\xc0" + bytes([12 + len(body) + len(owner) + 10])
    ans += owner + struct.pack(">HHIH", 1, 1, 60, 4) + socket.inet_aton(ip)
    return hdr + body + ans


class DnsTests(unittest.TestCase):
    def test_build(self):
        h = core("dns-build", "api.open-meteo.com", "0x1234").strip()
        b = bytes.fromhex(h)
        self.assertEqual(b[:12], struct.pack(">HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0))   # RD set, 1 question
        self.assertEqual(b[12:], b"\x03api\x0aopen-meteo\x03com\x00\x00\x01\x00\x01")
        self.assertEqual(core("dns-build", "a" * 64 + ".com", 1).strip(), "-1")      # label > 63

    def test_parse(self):
        self.assertEqual(core("dns-parse", dns_answer(7, "ip-api.com", "208.95.112.1").hex(), 7).strip(),
                         "1 208.95.112.1")
        self.assertEqual(core("dns-parse", dns_answer(7, "ip-api.com", "1.2.3.4", compress=False).hex(), 7).strip(),
                         "1 1.2.3.4")
        cn = dns_answer(9, "wttr.in", "5.9.243.187", cname="edge.wttr.in")
        self.assertEqual(core("dns-parse", cn.hex(), 9).strip(), "1 5.9.243.187")
        self.assertEqual(core("dns-parse", dns_answer(7, "x.y", "1.2.3.4").hex(), 8).strip(), "-1")   # wrong id
        self.assertEqual(core("dns-parse", dns_answer(7, "nx.invalid", "0.0.0.0", rcode=3).hex(), 7).strip(), "-2")
        self.assertEqual(core("dns-parse", dns_answer(7, "x.y", "1.2.3.4")[:20].hex(), 7).strip(), "-1")  # short


class HttpAndMiscTests(Tmp):
    def test_slip_cli_accepts_its_options(self):
        # the car run 2026-12-10: "unknown option --tty" made the pump die on every tick
        r = subprocess.run([DAEMON, "slip", "--tty", os.path.join(self.tmp, "no-tty"), "--tun",
                            os.path.join(self.tmp, "no-tun"), "--state", self.tmp], capture_output=True, text=True)
        self.assertNotIn("unknown option", r.stdout)
        self.assertEqual(r.returncode, 1)
        with open(os.path.join(self.tmp, "netlink.log")) as f:
            self.assertIn("slip: cannot open", f.read())

    def test_http_plain(self):
        p = self.file("r", "HTTP/1.1 200 OK\r\nDate: Thu, 03 Dec 2026 02:47:31 GMT\r\nContent-Length: 2\r\n\r\n{}")
        self.assertEqual(core("http", p), "1 200 02:47 2\n{}")

    def test_http_chunked(self):
        p = self.file("r", "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n4\r\n{\"a\"\r\n3;x=1\r\n:1}\r\n0\r\n\r\n")
        self.assertEqual(core("http", p), "1 200 - 7\n{\"a\":1}")

    def test_http_error_status(self):
        p = self.file("r", "HTTP/1.0 429 Too Many Requests\r\n\r\nslow down")
        self.assertTrue(core("http", p).startswith("1 429 "))
        self.assertTrue(core("http", self.file("g", "garbage")).startswith("0 "))

    def test_nmea(self):
        rmc = "$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A"
        self.assertEqual(core("nmea", rmc).strip(), "481173 115167")
        self.assertEqual(core("nmea", rmc.replace("*6A", "*00")).strip(), "none")           # bad checksum
        void = "$GPRMC,123519,V,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W"
        self.assertEqual(core("nmea", void).strip(), "none")                              # no fix
        gga = "$GPGGA,123519,4807.038,S,01131.000,W,1,08,0.9,545.4,M,46.9,M,,"
        self.assertEqual(core("nmea", gga).strip(), "-481173 -115167")
        self.assertEqual(core("latlon", "50.4501, 30.5234").strip(), "504501 305234")
        self.assertEqual(core("latlon", "-33.9,151.2").strip(), "-339000 1512000")
        self.assertEqual(core("latlon", "91,0").strip(), "none")

    def test_small_helpers(self):
        self.assertEqual(core("wmo", 3).strip(), "Overcast")
        self.assertEqual(core("wmo", 95).strip(), "Thunderstorm")
        self.assertEqual(core("hhmm", "23:30", 7200).strip(), "01:30")
        self.assertEqual(core("hhmm", "00:10", -3600).strip(), "23:10")
        self.assertEqual(core("fixed", -54, 1).strip(), "-5.4")
        self.assertEqual(core("fixed", -4, 1).strip(), "-0.4")
        self.assertEqual(core("fixed", 1234567, 4).strip(), "123.4567")
        self.assertEqual(core("ipv4", "1.1.1.1").strip(), "1.1.1.1 53")
        self.assertEqual(core("ipv4", "127.0.0.1:5353").strip(), "127.0.0.1 5353")
        self.assertEqual(core("ipv4", "ip-api.com").strip(), "none")
        self.assertEqual(core("wttr", "-4°C|Overcast |93%").strip(), "-40|Overcast|93")
        self.assertEqual(core("wttr", "+12°C|Light rain|70").strip(), "120|Light rain|70")
        self.assertEqual(core("wttr", "Unknown location").strip(), "none")


class ScreenTests(unittest.TestCase):
    ONLINE = ("phase=2", "online=1", "stack=/idrive", "local_ip=160.48.199.225", "dns=160.48.199.3 (udp)",
              "dns_ms=12", "tcp_ms=40", "have_loc=1", "loc_src=IP", "loc_name=Kyiv, Ukraine", "lat_e4=504501",
              "lon_e4=305234", "public_ip=203.0.113.7", "have_wx=1", "temp_e1=-54", "cond=Overcast", "wind_e1=72",
              "humidity=93", "updated=04:47", "wx_src=open-meteo", "next_s=300")
    COLUMNS = 33                                           # a stock label row, measured in the emulator
    WIFI, PASS, LAST = 8, 9, 10

    def test_online(self):
        self.assertEqual(core("screen", *self.ONLINE).split("\n"), [
            "Internet: OK via /idrive, 40 ms",
            "Local IP 160.48.199.225",
            "Public IP 203.0.113.7",
            "DNS 160.48.199.3 (udp) 12 ms",
            "Location: Kyiv, Ukraine (IP)",
            "50.4501, 30.5234",
            "Weather: -5.4 C, Overcast",
            "Wind 7.2 km/h, Humidity 93%",
            "",
            "",
            "Updated 04:47, next in 5 min",
            ""])

    def test_wifi_lines(self):
        out = core("screen", "phase=2", "wifi_looked=3", "wifi_ssid=MyBMW 1234", "wifi_pass=s3cret-pass",
                   "wifi_src=file:/etc/x.conf").split("\n")
        self.assertEqual(out[self.WIFI:self.LAST], ["Car Wi-Fi: MyBMW 1234", "Password: s3cret-pass"])
        out = core("screen", "phase=2", "wifi_looked=12").split("\n")
        self.assertEqual(out[self.WIFI:self.LAST], ["Car Wi-Fi: not found (12 tried)", ""])
        out = core("screen", "phase=2", "wifi_looked=2", "wifi_ssid=Car", "wifi_src=cmd:/x").split("\n")
        self.assertEqual(out[self.WIFI:self.LAST], ["Car Wi-Fi: Car", "Password: not found yet"])
        out = core("screen", "phase=2", "wifi_looked=1", "wifi_pass=" + "p" * 30).split("\n")
        self.assertEqual(out[self.WIFI:self.LAST], ["Car Wi-Fi: name not found yet", "p" * 30])   # no room for a title

    def test_offline_and_checking(self):
        for args, first in (((), "Internet: not checked yet"), (("phase=1",), "Internet: checking..."),
                            (("phase=2", "fail=no route (stacks default)"), "Internet: no")):
            lines = core("screen", *args).split("\n")
            self.assertEqual(len(lines), 12, lines)        # always 11 lines + final newline
            self.assertEqual(lines[0], first)
        self.assertEqual(lines[1], "no route (stacks default)")
        self.assertEqual(core("screen", "phase=1", "updated=04:47").split("\n")[self.LAST], "Updated 04:47, checking...")
        self.assertEqual(core("screen", "phase=2", "next_s=45").split("\n")[self.LAST], "Next check in 45 s")
        self.assertEqual(core("screen", "phase=2", "next_s=-1", "gave_up=10").split("\n")[self.LAST],
                         "10 tries failed: Check now")

    def test_screens_without_a_result_say_why(self):
        for args, why in (((), "Not checked yet: press Check now"), (("phase=1",), "Checking...")):
            lines = core("screen", *args).split("\n")
            self.assertEqual((lines[1], lines[4]), (why, why))                 # "Network", "Location and weather"

    def test_rows_fit_the_screen(self):
        widest = ("phase=2", "online=1", "stack=/idrive", "local_ip=255.255.255.255", "dns=255.255.255.255 (udp)",
                  "dns_ms=9999", "tcp_ms=9999", "have_loc=1", "loc_src=manual", "lat_e4=-899999", "lon_e4=-1799999",
                  "loc_name=Llanfairpwllgwyngyll, United Kingdom", "public_ip=255.255.255.255", "have_wx=1",
                  "temp_e1=-999", "cond=Thunderstorm with heavy hail", "wind_e1=1999", "humidity=100",
                  "updated=23:59", "next_s=359940", "wifi_looked=99", "wifi_ssid=" + "S" * 32, "wifi_pass=" + "p" * 63)
        for args in (widest, ("phase=2", "fail=" + "f" * 70, "wx_fail=" + "w" * 46, "wifi_looked=99")):
            lines = core("screen", *args).split("\n")
            for line in lines:
                self.assertLessEqual(len(line), self.COLUMNS, line)
        place = core("screen", *widest).split("\n")[4]
        self.assertTrue(place.endswith(" (manual)"), place)                 # a long name does not push the source out

    def test_a_cut_keeps_whole_characters(self):
        name = "\u00e9" * 40
        place = core("screen", "phase=2", "have_loc=1", "loc_src=IP", "loc_name=" + name).split("\n")[4]
        self.assertLessEqual(len(place.encode()), self.COLUMNS)
        place.encode().decode()                                             # still valid UTF-8


class FakeDns(threading.Thread):
    """UDP DNS: every A query -> 127.0.0.1, except names in `nx` (NXDOMAIN)."""
    def __init__(self, nx=()):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.nx, self.queries = set(nx), []

    def run(self):
        while True:
            try:
                data, peer = self.sock.recvfrom(512)
            except OSError:
                return
            qid = struct.unpack(">H", data[:2])[0]
            i, labels = 12, []
            while data[i]:
                labels.append(data[i + 1:i + 1 + data[i]].decode())
                i += 1 + data[i]
            name = ".".join(labels)
            self.queries.append(name)
            self.sock.sendto(dns_answer(qid, name, "127.0.0.1", rcode=3 if name in self.nx else 0), peer)


class FakeWeb(BaseHTTPRequestHandler):
    hits = []

    def do_GET(self):
        FakeWeb.hits.append((self.headers.get("Host"), self.path, self.headers.get("User-Agent")))
        if self.path.startswith("/json/"):
            body = json.dumps(IP_API)
        elif self.path.startswith("/v1/forecast"):
            body = json.dumps(OPEN_METEO)
        elif self.path.startswith("/50.45,30.52"):
            body = "+3°C|Light snow |88%"
        else:
            self.send_error(404)
            return
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class DaemonTests(Tmp):
    def setUp(self):
        super().setUp()
        FakeWeb.hits = []
        self.web = ThreadingHTTPServer(("127.0.0.1", 0), FakeWeb)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.dns = FakeDns(nx={"broken.test"})
        self.dns.start()

    def tearDown(self):
        self.web.shutdown()
        self.web.server_close()
        self.dns.sock.close()
        super().tearDown()

    def conf(self, extra=""):
        # 192.0.2.1 (TEST-NET, never answers) first: the daemon must fall through to the next resolver
        return self.file("netlink.conf", "\n".join([
            "dns=192.0.2.1,127.0.0.1:%d" % self.dns.port, "dns_system=0", "route_probe=127.0.0.1",
            "http_port=%d" % self.web.server_address[1], "geo_host=geo.test", "weather_host=wx.test",
            "weather2_host=wttr.test", "wifi_sources=file:%s/none.conf" % self.tmp, extra, ""]))

    def run_daemon(self, *args, conf=None, timeout=60):
        return subprocess.run([DAEMON, *args, "--state", self.tmp, "--conf", conf or self.conf()],
                              capture_output=True, text=True, timeout=timeout)

    def test_once_end_to_end(self):
        r = self.run_daemon("once")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.split("\n")
        self.assertRegex(lines[0], r"^Internet: OK via default, \d+ ms$")
        self.assertEqual(lines[1], "Local IP 127.0.0.1")
        self.assertEqual(lines[2], "Public IP 203.0.113.7")
        self.assertRegex(lines[3], r"^DNS 127\.0\.0\.1:\d+ \(udp\) \d+ ms$")
        self.assertEqual(lines[4], "Location: Kyiv, Ukraine (IP)")
        self.assertEqual(lines[5], "50.4501, 30.5234")
        self.assertEqual(lines[6], "Weather: -5.4 C, Overcast")
        self.assertEqual(lines[7], "Wind 7.2 km/h, Humidity 93%")
        self.assertEqual(lines[8:10], ["Car Wi-Fi: not found (1 tried)", ""])
        self.assertRegex(lines[10], r"^Updated \d\d:\d\d$")                # `once` has no next check
        with open(os.path.join(self.tmp, "screen.txt")) as f:
            self.assertEqual(f.read(), r.stdout)
        hosts = [h[0].split(":")[0] for h in FakeWeb.hits]
        self.assertEqual(hosts, ["geo.test", "wx.test"])
        self.assertTrue(all(h[2] == "NetLink/0.1" for h in FakeWeb.hits))
        self.assertIn("latitude=50.45&longitude=30.52", FakeWeb.hits[1][1])     # rounded to 0.01

    def test_manual_location_and_wttr_fallback(self):
        r = self.run_daemon("once", conf=self.conf("weather_host=broken.test\nlat=50.45\nlon=30.52\nname=Home"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.split("\n")
        self.assertEqual(lines[4], "Location: Home (manual)")
        self.assertEqual(lines[6], "Weather: 3.0 C, Light snow")
        self.assertRegex(lines[10], r"^Updated \d\d:\d\d GMT")           # wttr.in gives no UTC offset

    def test_gps_file(self):
        gps = self.file("gps.txt", "$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A\n")
        r = self.run_daemon("once", conf=self.conf("gps_file=" + gps))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("(GPS)", r.stdout.split("\n")[4])
        self.assertEqual(r.stdout.split("\n")[5], "48.1173, 11.5167")

    def test_offline(self):
        conf = self.file("off.conf", "dns=127.0.0.1:%d\ndns_system=0\nroute_probe=127.0.0.1\nwifi_sources=\n"
                                     "http_port=%d\ngeo_host=broken.test\nweather2_host=\n"
                         % (self.dns.port, self.web.server_address[1]))
        r = self.run_daemon("once", conf=conf)
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertEqual(r.stdout.split("\n")[0], "Internet: no")
        self.assertIn("DNS", r.stdout.split("\n")[1])                       # the reason has its own row

    def test_serve_stops_trying_until_check_now(self):
        conf = self.file("off.conf", "dns=127.0.0.1:%d\ndns_system=0\nroute_probe=127.0.0.1\nwifi_sources=\n"
                                     "http_port=%d\ngeo_host=broken.test\nweather2_host=\nmax_tries=2\nretry=10\n"
                         % (self.dns.port, self.web.server_address[1]))
        p = subprocess.Popen([DAEMON, "serve", "--state", self.tmp, "--conf", conf],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log = os.path.join(self.tmp, "netlink.log")
        screen = os.path.join(self.tmp, "screen.txt")

        def wait_for(path, text, s=40):
            end = time.time() + s
            while time.time() < end:
                if os.path.exists(path) and text in open(path).read():
                    return True
                time.sleep(0.2)
            return False
        try:
            self.assertTrue(wait_for(screen, "2 tries failed: Check now"))
            self.assertIn("offline after 2 checks", open(log).read())
            time.sleep(1.5)
            self.assertEqual(open(log).read().count("offline after"), 1)      # no more checks by itself
            open(os.path.join(self.tmp, "refresh"), "w").close()
            self.assertTrue(wait_for(log, "refresh requested"))
        finally:
            subprocess.run([DAEMON, "stop", "--state", self.tmp, "--conf", conf], stdout=subprocess.DEVNULL)
            if p.poll() is None:
                p.kill()
            p.wait()

    def test_serve_refresh_stop(self):
        conf = self.conf()
        p = subprocess.Popen([DAEMON, "serve", "--state", self.tmp, "--conf", conf],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            screen = os.path.join(self.tmp, "screen.txt")
            deadline = time.time() + 30
            while time.time() < deadline:
                if os.path.exists(screen):
                    with open(screen) as f:
                        if "next in" in f.read():
                            break
                time.sleep(0.2)
            with open(screen) as f:
                self.assertIn("next in 5 min", f.read())
            self.assertTrue(os.path.exists(os.path.join(self.tmp, "netlink.pid")))
            st = self.run_daemon("status", conf=conf)
            self.assertEqual(st.returncode, 0, st.stdout)
            self.assertNotIn("(not running)", st.stdout)
            n = len(FakeWeb.hits)
            open(os.path.join(self.tmp, "refresh"), "w").close()          # what "Check now" does
            deadline = time.time() + 15
            while time.time() < deadline and len(FakeWeb.hits) < n + 2:
                time.sleep(0.2)
            self.assertGreaterEqual(len(FakeWeb.hits), n + 2)
            r = self.run_daemon("stop", conf=conf)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            p.wait(timeout=10)
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "netlink.pid")))
            with open(screen) as f:
                self.assertEqual(f.read().rstrip("\n").split("\n")[-1], "Stopped")
            self.assertEqual(self.run_daemon("status", conf=conf).returncode, 1)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()


class WifiTests(Tmp):
    def parse(self, text):
        return core("wifi", self.file("w", text)).rstrip("\n")

    def test_formats(self):
        self.assertEqual(self.parse("interface=uap0\nssid=MyBMW 1234\nwpa=2\nwpa_key_mgmt=WPA-PSK\n"
                                    "wpa_passphrase=abcd1234efgh\n"), "3|MyBMW 1234|abcd1234efgh")       # hostapd
        self.assertEqual(self.parse("AP settings:\nSSID = Car_AP\nBSSID = 00:11:22:33:44:55\n"
                                    "WPA passphrase = \"pass word 99\"\n"), "3|Car_AP|pass word 99")    # uaputl-like
        self.assertEqual(self.parse("ap_config={\n\tSSID=\"NBT_EVO\"\n\tPSK=\"0123456789\"\n}\n"),
                         "3|NBT_EVO|0123456789")                                                       # uap.conf
        self.assertEqual(self.parse("<wlan>\n  <ssid>X5 Wifi</ssid>\n  <passphrase>qwertyuiop</passphrase>\n</wlan>"),
                         "3|X5 Wifi|qwertyuiop")
        self.assertEqual(self.parse('{\n "ap_ssid": "j-car",\n "ap_password": "longenough",\n}'),
                         "3|j-car|longenough")

    def test_rejects(self):
        self.assertEqual(self.parse("# ssid=commented\nbssid=00:11\nignore_broadcast_ssid=0\nwpa_psk_file=/etc/p\n"
                                    "key_mgmt=WPA-PSK\npassword=short\n"), "0||")
        self.assertEqual(self.parse("ssid=" + "x" * 33 + "\n"), "0||")
        self.assertEqual(self.parse("ssid=OnlyName\n"), "1|OnlyName|")

    def test_hidden_network_is_not_the_car_wifi(self):
        # hostapd with two networks: the hidden CarPlay link first, the one people see after "bss="
        two = ("interface=uap0\nssid=CarPlayLink\nignore_broadcast_ssid=1\nwpa_passphrase=carplay-secret\n"
               "bss=uap1\nssid=BMW 12345\nwpa_passphrase=visible-pass\n")
        self.assertEqual(self.parse(two), "3|BMW 12345|visible-pass")
        self.assertEqual(self.parse("interface=uap0\nssid=Hidden\nignore_broadcast_ssid=1\n"), "1|Hidden|")
        self.assertEqual(self.parse("interface=uap0\nssid=First\nbss=uap1\nssid=Second\n"), "1|First|")


class WifiDaemonTests(DaemonTests):
    def conf(self, extra=""):
        return super().conf(extra)

    def once(self, sources):
        r = self.run_daemon("once", conf=self.conf("wifi_sources=" + sources))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.tmp, "wifi.txt")) as f:
            return r.stdout.split("\n")[8:10], f.read()

    def test_file_source_and_log(self):
        cfg = self.file("hostapd.conf", "ssid=CarNet\nwpa_passphrase=topsecret1\n")
        lines, log = self.once("file:%s/missing.conf; file:%s" % (self.tmp, cfg))
        self.assertEqual(lines, ["Car Wi-Fi: CarNet", "Password: topsecret1"])
        self.assertIn("missing.conf: missing", log)
        self.assertIn("ssid + passphrase", log)
        self.assertNotIn("topsecret1", log)                                  # the password stays off the log

    def test_name_from_hostapd_password_only_from_the_same_network(self):
        ap = self.file("hostapd.conf", "interface=uap0\nssid=Real AP\nwpa=2\n")
        carplay = self.file("iap2_Wifi.cfg", "ssid=CarPlayOnly\npassphrase=carplay-pass\n")
        same = self.file("iap2_same.cfg", "ssid=Real AP\npassphrase=the-real-pass\n")
        lines, log = self.once("file:%s;file:%s" % (ap, carplay))
        self.assertEqual(lines, ["Car Wi-Fi: Real AP", "Password: not found yet"])
        self.assertIn('another network "CarPlayOnly", skipped', log)
        self.assertIn('ssid only "Real AP"', log)
        self.assertNotIn("carplay-pass", log)
        lines, log = self.once("file:%s;file:%s;file:%s" % (ap, carplay, same))
        self.assertEqual(lines, ["Car Wi-Fi: Real AP", "Password: the-real-pass"])

    def test_cmd_source(self):
        tool = self.file("uaputl", "#!/bin/sh\necho \"SSID = Cmd AP\"\necho \"WPA passphrase = from-the-tool\"\n")
        os.chmod(tool, 0o755)
        lines, log = self.once("cmd:/nonexistent/uaputl sys_config;cmd:%s sys_config" % tool)
        self.assertEqual(lines[0], "Car Wi-Fi: Cmd AP")
        self.assertEqual(lines[1], "Password: from-the-tool")
        self.assertIn("no such tool", log)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "wifi-cmd.out")))

    def test_scan_source_and_not_found(self):
        d = os.path.join(self.tmp, "etc", "net", "x")
        os.makedirs(os.path.join(self.tmp, "etc", "system", "wlan"))
        os.makedirs(d)
        with open(os.path.join(d, "wifi.conf"), "w") as f:                    # under a "net" dir: skipped
            f.write("ssid=Wrong\npsk=wrongwrong\n")
        with open(os.path.join(self.tmp, "etc", "other.conf"), "w") as f:      # name does not match: not read
            f.write("ssid=Wrong\npsk=wrongwrong\n")
        lines, log = self.once("scan:%s/etc" % self.tmp)
        self.assertEqual(lines, ["Car Wi-Fi: not found (1 tried)", ""])
        self.assertIn("0 matching files", log)
        with open(os.path.join(self.tmp, "etc", "system", "wlan", "uap0.cfg"), "w") as f:
            f.write("SSID=ScanNet\nPSK=scanned-pass\n")
        lines, log = self.once("bogus:x;scan:%s/etc" % self.tmp)
        self.assertEqual(lines[0], "Car Wi-Fi: ScanNet")
        self.assertIn("unknown source type", log)

    # the inherited end-to-end tests run once more with this class; skip them
    test_once_end_to_end = test_manual_location_and_wttr_fallback = test_gps_file = None
    test_offline = test_serve_refresh_stop = test_serve_stops_trying_until_check_now = None


if __name__ == "__main__":
    unittest.main()
