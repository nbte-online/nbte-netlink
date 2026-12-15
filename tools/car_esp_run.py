#!/usr/bin/env python3
"""One offline run in the car: ESP32 over USB serial -> NetLink update -> walk the esp-usb path -> watch it live.

No internet is needed on the laptop. Needs: the ENET cable, SSH open on the head unit, the ESP32 (firmware 1.1.0+),
the phone hotspot on. Run from the repo root with the installer venv (paramiko + pyserial):

    installer/.venv/bin/python -I apps/netlink/tools/car_esp_run.py

Steps (each asks before it changes anything, Enter = yes):
  1. ESP32 on the laptop USB: firmware version, hotspot name/password sent to it, it joins the hotspot (proves the
     phone side before the car). Skip with --skip-esp (e.g. the ESP32 is already in the car).
  2. You move the ESP32 to the car USB (the data port: music / CarPlay).
  3. SSH: back up the NetLink plugin folder to local/backups/car-netlink-<time>/, upload the changed files of
     packages/NetLink (write .part -> sha256 read-back -> mv), drop the old coding_shell test line, restart the daemon.
  4. Setup requests: path esp-usb + the hotspot (the password goes over SSH stdin, never on a command line).
  5. Watch: Setup screen, ESP32 status/scan, new log lines; when the head unit is online: ping and DNS on /nbte.
     Ctrl-C stops watching (nothing is undone; NetLink keeps the path). Everything is saved to local/runs/.

The password is never written to a file on the laptop or printed; on the head unit it lives in setup.conf (0600),
as when entered on the car screen.
"""
import argparse
import getpass
import glob
import hashlib
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, "installer"))

PKG = os.path.join(ROOT, "packages", "NetLink")
FW_JSON = os.path.join(ROOT, "esp32", "firmware", "firmware.json")
STATE = "/dev/shmem/netlink"
DIRS = ["/var/opt/hmi/data/ID5/Plugins/NetLink", "/opt/hmi/ID5/data/rw/Plugins/NetLink",
        "/fs/sda0/opt/hmi/ID5/data/rw/Plugins/NetLink"]
ENV = "PATH=/proc/boot:/bin:/usr/bin:/sbin:/usr/sbin:/opt/sys/bin LD_LIBRARY_PATH=/proc/boot:/lib:/usr/lib:/lib/dll"

LOG = None


def out(text=""):
    """Print a line and append it to the run log, when one is open."""
    print(text, flush=True)
    if LOG:
        LOG.write(text + "\n")
        LOG.flush()


def ask(question, default=True):
    """Ask a yes/no question on the console; Enter takes the default."""
    hint = "[Y/n]" if default else "[y/N]"
    try:
        a = input("%s %s " % (question, hint)).strip().lower()
    except EOFError:
        a = ""
    return default if not a else a.startswith(("y", "т", "д"))


# ---- ESP32 over the laptop USB (SLIP frames: 'C' command, 'R' reply " *XX") -------------------------------------
END, ESC = 0xC0, 0xDB


def slip(kind, data):
    """Wrap a command or reply kind and its data into one SLIP frame (bytes)."""
    o = bytearray([END])
    for b in bytes([kind]) + data:
        o += bytes([ESC, 0xDC]) if b == END else bytes([ESC, 0xDD]) if b == ESC else bytes([b])
    o.append(END)
    return bytes(o)


class Esp:
    """The ESP32 on a laptop USB serial port, speaking SLIP frames."""
    def __init__(self, port):
        import serial
        self.s = serial.Serial(port, 921600, timeout=0.05)
        self.buf, self.esc = bytearray(), False
        time.sleep(1.0)
        self.s.reset_input_buffer()

    def frames(self, secs):
        """Yield every complete SLIP frame read from the port during the next secs seconds."""
        t = time.time() + secs
        while time.time() < t:
            for b in self.s.read(4096):
                if b == END:
                    if self.buf:
                        yield bytes(self.buf)
                    self.buf = bytearray()
                elif self.esc:
                    self.esc = False
                    self.buf.append(END if b == 0xDC else ESC if b == 0xDD else b)
                elif b == ESC:
                    self.esc = True
                else:
                    self.buf.append(b)

    def cmd(self, text, wait=4.0, want=None):
        """Send a text command; return the first reply (checksum suffix removed) that contains want, or None."""
        self.s.write(slip(ord("C"), text.encode()))
        for f in self.frames(wait):
            if f[:1] == b"R":
                r = f[1:].decode(errors="replace")
                if " *" in r[-4:]:
                    r = r[:r.rindex(" *")]
                if want is None or want in r:
                    return r
        return None

    def close(self):
        self.s.close()


def field(status, key):
    """Value of key=value in a status line, or an empty string."""
    for w in (status or "").split():
        if w.startswith(key + "="):
            return w[len(key) + 1:]
    return ""


def esp_step(args, ssid, psk):
    """Check the ESP32 on the laptop and make it join the hotspot; True when it is online."""
    ports = [args.port] if args.port else sorted(glob.glob("/dev/cu.usbserial-*") + glob.glob("/dev/cu.wchusbserial*")
                                                 + glob.glob("/dev/cu.SLAB_USBtoUART*"))
    if not ports:
        out("ESP32: no USB serial port on the laptop (/dev/cu.usbserial-*). Plug it in, or run with --skip-esp.")
        return False
    out("ESP32 on %s" % ports[0])
    e = Esp(ports[0])
    try:
        st = e.cmd("status", want="ok nbt_esp32")
        if not st:
            out("ESP32: no answer to 'status' (wrong firmware? flash esp32/firmware via the web flasher)")
            return False
        ver = st.split()[2] if len(st.split()) > 2 else "?"
        want = "?"
        try:
            import json
            want = json.load(open(FW_JSON))["version"]
        except Exception:  # noqa: BLE001
            pass
        out("ESP32 firmware %s (staged %s), wifi=%s ssid=%s" % (ver, want, field(st, "wifi"), field(st, "ssid")))
        if "link=" not in st:
            out("ESP32: this firmware has no USB IP link (needs 1.1.0+). Flash esp32/firmware first.")
            return False
        if field(st, "ssid") != ssid or field(st, "wifi") != "up":
            r = e.cmd('wifi "%s" "%s"' % (ssid, psk), wait=6, want="ok wifi")
            out("ESP32: %s" % (r or "no answer to wifi").replace(psk, "***"))
        out("ESP32: waiting for it to join %s (up to 40 s)..." % ssid)
        t = time.time() + 40
        while time.time() < t:
            st = e.cmd("status", want="ok nbt_esp32")
            if field(st, "wifi") == "up" and (" ssid=%s " % ssid) in (st or ""):
                out("ESP32 ONLINE on %s: ip=%s rssi=%s" % (ssid, field(st, "ip"), field(st, "rssi")))
                return True
            time.sleep(3)
        out("ESP32 did not join %s (wrong password, 5 GHz only, or the hotspot screen closed). It sees:" % ssid)
        e.cmd("scan", wait=1)                           # starts an async scan; the result comes as its own reply
        r = None
        for f in e.frames(12):
            if f[:1] == b"R" and b"scan" in f:
                r = f[1:].decode(errors="replace")
                break
        out("  " + (r or "no scan result"))
        return False
    finally:
        e.close()


# ---- head unit over SSH -------------------------------------------------------------------------------------------
class Hu:
    """The head unit over SSH."""
    def __init__(self, host, user, password, port=22):
        import nbt_apps
        self.s = nbt_apps.SshBootstrap(host, user, password, port, log=out)

    def connect(self):
        self.s.connect()

    def sh(self, cmd, data=None, timeout=60):
        rc, o, e = self.s.run(cmd, data=data, timeout=timeout)
        return rc, (o + e)

    def text(self, cmd, timeout=30):
        """Output of a remote command; an SSH error comes back as text instead of an exception."""
        try:
            return self.sh(cmd, timeout=timeout)[1]
        except Exception as e:  # noqa: BLE001 - a dropped SSH must not end the watch
            return "(ssh: %s)" % e

    def read(self, path):
        rc, o = self.sh("cat '%s' 2>/dev/null" % path)
        return o if rc == 0 else None

    def readb(self, path):
        return self.s.read(path)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def update_netlink(hu, dest, run_dir):
    """backup -> write .part -> sha256 read-back -> mv; only changed files."""
    names = sorted(n for n in os.listdir(PKG) if os.path.isfile(os.path.join(PKG, n)) and not n.startswith("."))
    remote = set(hu.text("ls '%s'" % dest).split())
    bdir = os.path.join(run_dir, "backup")
    os.makedirs(bdir, exist_ok=True)
    for n in sorted(remote):
        if n.endswith(".part") or n == "setup.conf":       # setup.conf holds the hotspot password: not copied here
            continue
        try:
            with open(os.path.join(bdir, n), "wb") as fh:
                fh.write(hu.readb("%s/%s" % (dest, n)))
        except Exception:  # noqa: BLE001 - folders etc.
            pass
    os.chmod(bdir, 0o700)
    out("Backup of %s -> %s (%d files)" % (dest, bdir, len(os.listdir(bdir))))
    todo = []
    for n in names:
        data = open(os.path.join(PKG, n), "rb").read()
        old = os.path.join(bdir, n)
        if os.path.exists(old) and sha(open(old, "rb").read()) == sha(data):
            continue
        todo.append((n, data))
    if not todo:
        out("NetLink on the car is already the staged build")
        return False
    plugin_changed = any(n == "NetLink" for n, _ in todo)
    if True:                                            # the daemon holds netlink-qnx open; stop it first
        hu.sh("test -x '%s/netlink-qnx' && '%s/netlink-qnx' stop; true" % (dest, dest))
    for n, data in todo:
        part = "%s/.%s.part" % (dest, n)
        rc, o = hu.sh("cat > '%s'" % part, data=data)
        back = hu.readb(part)
        if rc or sha(back) != sha(data):
            hu.sh("rm -f '%s'" % part)
            raise SystemExit("write/verify failed for %s: %s (old file left as it was)" % (n, o.strip()))
        mode = "chmod 755 '%s/%s'; " % (dest, n) if os.access(os.path.join(PKG, n), os.X_OK) else ""
        rc, o = hu.sh("mv -f '%s' '%s/%s' && %strue" % (part, dest, n, mode))
        if rc:
            raise SystemExit("mv %s: %s" % (n, o))
        out("  %-24s %7d bytes  verified" % (n, len(data)))
    if plugin_changed:
        out("  NOTE: the plugin library changed too; it loads with the next iDrive restart (the daemon is enough now)")
    return True


def clean_conf(hu, dest):
    """Remove the old coding_shell test line and coding-wrap.sh from the plugin folder on the unit."""
    conf = hu.read("%s/netlink.conf" % dest)
    if conf is None:
        return
    keep = [l for l in conf.splitlines() if not l.strip().startswith("coding_shell")]
    if len(keep) != len(conf.splitlines()):
        new = "\n".join(keep) + ("\n" if keep else "")
        hu.sh("cat > '%s/netlink.conf'" % dest, data=new.encode())
        out("netlink.conf: removed the coding_shell test line (backed up)")
    if "coding-wrap.sh" in hu.text("ls '%s'" % dest):
        hu.sh("rm -f '%s/coding-wrap.sh'" % dest)
        out("removed coding-wrap.sh (backed up)")


def daemon_pid(hu):
    """Pid of the running netlink-qnx daemon, or an empty string."""
    p = (hu.read(STATE + "/netlink.pid") or "").strip()  # noqa
    if p.isdigit() and hu.sh("kill -0 %s" % p)[0] == 0:
        return p
    return ""


def start_daemon(hu, dest):
    """Restart the netlink-qnx daemon detached and wait for its pid; True when it runs."""
    if daemon_pid(hu):
        hu.sh("'%s/netlink-qnx' stop; true" % dest)
        time.sleep(2)
    # no env/nohup on the head unit: shell assignments + QNX `on -d` (detached, survives the SSH session)
    hu.sh("cd '%s' && %s on -d ./netlink-qnx serve --conf '%s/netlink.conf' </dev/null >/dev/null 2>&1"
          % (dest, ENV, dest), timeout=15)
    for _ in range(10):
        time.sleep(1)
        p = daemon_pid(hu)
        if p:
            out("netlink-qnx running, pid %s" % p)
            return True
    out("netlink-qnx did not start from SSH; open Internet -> Setup on the car screen (the app starts it)")
    return False


def request(hu, text, secret=False):
    """one setup-request; waits until the daemon took the previous one (it deletes the file)."""
    for _ in range(20):
        if hu.sh("test -e %s/setup-request" % STATE)[0] != 0:
            break
        time.sleep(1)
    hu.sh("cat > %s/setup-request" % STATE, data=text.encode())
    out("request: %s" % (text.split("\n")[0] if secret else text))


def watch(hu, dest, run_dir, minutes):
    """Follow the Setup screen, log and ESP32 status for some minutes; True when NetLink reached Done."""
    seen_log = 0
    last_screen = ""
    online_at = None
    t_end = time.time() + minutes * 60
    out("\n=== watching (Ctrl-C to stop) ===")
    try:
        while time.time() < t_end:
            screen = hu.read(STATE + "/setup.txt") or ""
            if screen != last_screen:
                out("\n--- Setup screen %s ---" % time.strftime("%H:%M:%S"))
                for l in screen.splitlines():
                    if l.strip():
                        out("  " + l)
                last_screen = screen
            log = hu.read(STATE + "/netlink.log") or ""
            lines = log.splitlines()
            if len(lines) < seen_log:
                seen_log = 0
            for l in lines[seen_log:]:
                if l.startswith(("wifi:", "  dns:", "online via /idrive", "stack ", "weather")):
                    continue                            # the regular /idrive probe, not this run
                if any(k in l for k in ("setup", "slip", "esp", "usb", "serus", "tun", "nbte", "online", "error", "fail")):
                    out("  log: " + l)
            seen_log = len(lines)
            st = hu.read(STATE + "/esp-status")
            if st:
                out("  esp: wifi=%s ssid=%s ip=%s link=%s to_hu=%s from_hu=%s" % (
                    field(st, "wifi"), field(st, "ssid"), field(st, "ip"), field(st, "link"),
                    field(st, "to_hu"), field(st, "from_hu")))
            if "Done" in screen and not online_at:
                online_at = time.time()
                out("\n*** NetLink says Done: checking from the head unit ***")
                out(hu.text("SOCK=/nbte ping -c 3 1.1.1.1 2>&1", timeout=20))
                out(hu.text("cat %s/screen.txt" % STATE))
                out("\n*** INTERNET IN THE CAR. Drive out for better signal if you like; Ctrl-C ends the watch. ***")
            time.sleep(4)
    except KeyboardInterrupt:
        out("\nwatch stopped")
    return online_at is not None


def diagnostics(hu, dest):
    """Print the head unit state (USB, processes, network, NetLink files and log) for the run log."""
    out("\n=== diagnostics ===")
    for c in ["usb 2>/dev/null | grep -i -e 'Vendor' -e 'Product' -e 'Device Address'",
              "pidin -p devc-serusb -p io-pkt-v4-hc -p netlink-qnx arg 2>/dev/null",
              "ls /dev/serusb* 2>&1; ls /nbte/dev 2>&1 | grep -i -e tun -e serusb",
              "SOCK=/nbte ifconfig -a 2>&1", "SOCK=/nbte netstat -rn 2>&1",
              "ls -l %s" % STATE, "cat %s/esp-status %s/esp-scan %s/esp-reply 2>/dev/null" % (STATE, STATE, STATE),
              "tail -40 %s/netlink.log" % STATE]:
        out("$ " + c)
        out(hu.text(c))


def parse_args():
    """The command line of the run."""
    import nbt_web
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-esp", action="store_true", help="the ESP32 already knows the hotspot / is in the car")
    ap.add_argument("--port", help="ESP32 serial port on the laptop (default: first /dev/cu.usbserial-*)")
    ap.add_argument("--host", default=nbt_web.ENET_HOST)
    ap.add_argument("--ssh-port", type=int, default=22, help="2222 for the emulator")
    ap.add_argument("--user", default=nbt_web.DEFAULT_USER)
    ap.add_argument("--password", default=nbt_web.DEFAULT_PASS)
    ap.add_argument("--ssid", help="phone hotspot name (asked if not given)")
    ap.add_argument("--minutes", type=float, default=15, help="how long to watch (default 15)")
    return ap.parse_args()


def report_ssh_failure(error):
    """Say why SSH failed and look for the car on this laptop's networks (read-only)."""
    out("SSH failed: %s\nLooking for the car on this laptop's networks (read-only)..." % error)
    try:
        import nbt_netfind
        rep = nbt_netfind.find(ifaces=nbt_netfind.local_interfaces())
        out("status: %s, gateways: %s" % (rep["status"], ", ".join(
            "%s %s" % (g["kind"], g["ip"]) for g in rep["gateways"]) or "none"))
        for line in rep["advice"]:
            out("  " + line)
        if rep["status"] == "adapter-head":
            out("  (modBM / adapter network: or run  installer/.venv/bin/python -I installer/nbt_netfind.py --fix)")
    except Exception as e2:  # noqa: BLE001
        out("netfind: %s" % e2)
    out("SSH must be open on the head unit (it closes after every iDrive restart). Fix it and run again.")


def ask_hotspot(args):
    """(ssid, password) of the phone hotspot, asked when not given; SystemExit when out of range."""
    ssid = args.ssid or input("Phone hotspot name (exactly as on the phone): ").strip()
    psk = getpass.getpass("Hotspot password (not shown, not saved on the laptop): ")
    if not (1 <= len(ssid) <= 32 and 8 <= len(psk) <= 63):
        raise SystemExit("hotspot: name 1-32 chars, password 8-63")
    return ssid, psk


def find_plugin_dir(hu):
    """The NetLink folder on the head unit, announced in the log; SystemExit when it is not installed."""
    dest = next((d for d in DIRS if hu.sh("test -d '%s'" % d)[0] == 0), None)
    if not dest:
        raise SystemExit("NetLink is not installed on this head unit (no plugin folder); install it with App Installer")
    out("NetLink folder: %s, car version %s, staged %s" % (
        dest, (hu.read(dest + "/version.txt") or "?").strip(), open(os.path.join(PKG, "version.txt")).read().strip()))
    return dest


def main():
    """Run the whole car session: ESP32, update, setup requests, watch."""
    global LOG
    args = parse_args()

    run_dir = os.path.join(ROOT, "local", "runs", "car-esp-" + time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(run_dir, exist_ok=True)
    LOG = open(os.path.join(run_dir, "run.log"), "w")
    out("NetLink + ESP32 car run, log: %s" % os.path.join(run_dir, "run.log"))
    if not os.path.exists(os.path.join(PKG, "netlink-qnx")):
        raise SystemExit("packages/NetLink/netlink-qnx missing: run apps/netlink/build.sh first")

    ssid, psk = ask_hotspot(args)

    # 1. ESP32 on the laptop
    if not args.skip_esp:
        out("\n=== 1. ESP32 on the laptop USB (phone hotspot on, Maximize Compatibility on for iPhone) ===")
        ok = esp_step(args, ssid, psk)
        if not ok and not ask("ESP32 is not online. Go on with the car part anyway?", False):
            return 1
        input("\n=== 2. Unplug the ESP32 from the laptop, plug it into the car USB (music/CarPlay port), Enter ===")

    # 3. head unit
    out("\n=== 3. SSH to the head unit %s ===" % args.host)
    hu = Hu(args.host, args.user, args.password, args.ssh_port)
    try:
        hu.connect()
    except Exception as e:  # noqa: BLE001
        report_ssh_failure(e)
        return 1
    dest = find_plugin_dir(hu)
    if ask("Update NetLink on the car from packages/NetLink (backup first)?"):
        update_netlink(hu, dest, run_dir)
    clean_conf(hu, dest)
    start_daemon(hu, dest)

    # 4. requests
    out("\n=== 4. Setup: path esp-usb + hotspot ===")
    conf_path = (hu.read(dest + "/setup.conf") or "")
    if "path=esp-usb" not in conf_path:
        request(hu, "path esp-usb")
    request(hu, "hotspot\n%s\n%s" % (ssid, psk), secret=True)
    del conf_path

    # 5. watch
    ok = watch(hu, dest, run_dir, args.minutes)
    if not ok:
        diagnostics(hu, dest)
        out("\nNot online yet. Send me %s" % os.path.join(run_dir, "run.log"))
    else:
        diagnostics(hu, dest)
        out("\nDone. Log: %s" % os.path.join(run_dir, "run.log"))
    hu.s.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
