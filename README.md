# NetLink: the "Internet" screen and internet Setup for NBT Evo (ID6)

![The Internet screen](screenshot.png)

An iDrive app in the **ConnectedDrive** menu (row "Internet" after "Vehicle Apps", the same placement as Terminal
from ID6Term: `insertStateID="50" insertAfterFocusID="7514"`). Ukrainian version: [README.uk.md](README.uk.md).

The main screen shows:

1. whether there is internet, over which io-pkt stack / interface (`default`, `/idrive` ...) and local address;
2. which DNS resolved (system resolver, `160.48.199.3 (udp)`, `1.1.1.1 (udp)` ...), DNS and TCP time;
3. where the car is and from where (`manual` from the config, `GPS` from a file, else `IP` via ip-api.com), public IP;
4. the weather there (open-meteo.com, fallback wttr.in): temperature, condition, wind, humidity, update time;
5. the head unit's **own Wi-Fi** (access point uap0, 172.16.224.1): name and password when found (see below);
6. a status line: "Updated HH:MM (source), next in N min";
7. **Setup**: brings the internet into the car, turnkey (see below).

The check itself only reads. Traffic is plain HTTP (no TLS on the head unit yet), coordinates are rounded to 0.01°,
User-Agent `NetLink/0.1`, no personal data in requests.

## Setup: four ways in

Setup -> "How does the internet come in?":

| Button | Path key | Steps the daemon walks |
|--------|----------|------------------------|
| iPhone via Bluetooth | `bt-phone` | PAN profile in the coding -> iPhone connected (`pan0`) -> address from the iPhone (DHCP) -> firewall open for the link -> internet. **Failed on the car** (see below) |
| iPhone Wi-Fi hotspot | `wifi` | hotspot name and password -> joined the hotspot (wpa_supplicant) -> address -> firewall -> internet. **Does not work on the car**: the head unit has no Wi-Fi client (see below) |
| ESP32 via USB | `esp-usb` | ESP32 in a car USB port (USB serial CP210x/CH34x/FTDI, or CDC-ECM) -> USB network running (io-pkt stack `/nbte`, `tun0` + SLIP pump for serial) -> address -> hotspot name and password -> ESP32 knows the hotspot -> internet. **The working path** (see below) |
| ESP32 via Bluetooth | `esp-bt` | PAN profile in the coding -> ESP32 connected (`pan0`, ESP32 as NAP) -> address from the ESP32 -> firewall -> internet. **Failed on the car** (see below) |

The Setup screen (850) is a wizard: a heading with the current step ("Step 2/5: Connect the iPhone", or "Done: the
internet works"), two rows saying what to do now, and **only the button that step needs**:

| Step state | Button |
|------------|--------|
| PAN is off in the coding (Bluetooth paths) | **Change the coding** |
| the hotspot is not known yet, or joining it (Wi-Fi; a wrong password can be entered again) | **Choose the hotspot** |
| the coding could not be read, or the internet check failed | **Try again** |
| the user does something outside (pairs the phone, plugs in the ESP32) or the daemon works on its own | none |

Always there: **All steps** (860, the step rows: `ok` done, `>>` current, `--` still to come) and **Start over**.
**Undo the coding change** shows only when `backups/pan-before.txt` exists. Until the daemon has taken a newly chosen
path the heading says "Checking..." (the previous path's text is never shown). The plugin also starts the daemon
again within ~10 s if it died while the screen is in use. The buttons:

- **Change the coding**: the user's yes for the one persistent change, the PAN coding write (Bluetooth paths only;
  the screen says "Needs one coding change (PAN). Backed up first, can be undone"). The daemon
  then backs up the whole coding (`dumpc` -> `<plugin>/backups/coding-<time>.txt`, 0600; the PAN value before the
  first write -> `backups/pan-before.txt`, kept), writes `setc <GROUP>.PAN_PROFILE=<on>` + `store` (the group comes from `getc`), reads it back, and
  rolls the old value back when it did not stick. Nothing is written before this press, and nothing when the current
  value cannot be read. After the write the screen says: restart the head unit (hold the volume knob ~30 s).
- **Choose the hotspot** (0.3.4): on the ESP32 path a list of the networks the ESP32 sees (its last `scan` reply,
  strongest first, up to 6; state 920): pick one and type only the password. **Type the name** opens the HMI's own
  speller (RHMI `<input>`, states 870 name -> 900 password) for anything else, and it is the only way on the Wi-Fi
  path. When the ESP32 already reports `wifi=up`, the hotspot step counts as done. The text goes to
  the daemon in `setup-request` (0600) and is kept in `<plugin>/setup.conf` (0600). The password is never logged.
- **Try again**: request `retry`, the current step's action at once (no wait for the retry timer).
- **Start over**: stops our wpa_supplicant / dhcp.client / `/nbte` stack, puts the pf anchors back as they
  were, forgets the path.
- **Undo the coding change**: writes `pan-before.txt` back (same read-back check).

In the emulator the stock coding shell hangs; `sh work/emu-fake-coding.sh [off|on|remove]` points the daemon at a
fake one (RAM only) so the coding steps can be walked on screen.

Everything except the coding write is **runtime only**: dhcp.client, wpa_supplicant, the io-pkt stack `/nbte`, our
`pass quick on <iface> all` rule in the pf anchor (`filter_BT1` for Bluetooth, `filter_USB` for Wi-Fi / USB; the
original rules are saved to `<state>/pf-<anchor>.orig` and restored on Reset). After a head unit restart the
daemon reads `setup.conf` and walks the chosen path again.

Interface between the plugin and the daemon (`src/nl_setup_run.h`): the plugin writes one request per file to
`/dev/shmem/netlink/setup-request` (`path <key>`, `confirm`, `hotspot\n<name>\n<password>`, `reset`,
`restore-coding`); the daemon writes the screen to `/dev/shmem/netlink/setup.txt` (10 lines: title, 6 steps,
2 hints, status) and the RAM marker `coding-written`.

### Speller Parcels (found in the emulator)

The `<input>` sends every key to its `action` and the whole text with OK to its `resultAction`. The Parcel is
2 header bytes (`02 cc` key, `02 cd` result), a big-endian u16 count and that many UTF-16BE units; the delete key
arrives as the text `del`. `nl_speller_text()` turns it into UTF-8. OK does not close the speller: the app opens
the next state itself (`triggerEvent`; works for a child state and for going back to an ancestor, not for a
grandchild).

## Files

| File | What it is |
|------|------------|
| `src/netlink.c` | daemon `netlink-qnx` (`serve` / `once` / `stop` / `status`), host build `build/netlink-host` |
| `src/nl_core.[ch]` | pure functions: small JSON parser, DNS packets, HTTP (chunked), NMEA, Wi-Fi configs, screen text |
| `src/nl_sys.[ch]` | files, log, processes (`spawn` on QNX, fork/exec on the host), run with timeout |
| `src/nl_setup.[ch]` | Setup steps of the four paths and parsers of tool output (ifconfig, pidin, pfctl, coding, USB), form encoding, speller text |
| `src/nl_setup_run.[ch]` | the daemon side of Setup: probes, actions, coding write with backup / verify / rollback, pf, requests |
| `src/nl_net.h` | QNX 6.5 sockets (BSD `sin_len`, `SO_ERROR 0x1007`) / host sockets |
| `src/netlink_app.cpp` | HMI plugin `libNetLink.so` (file `NetLink`): summary + Check now + Network + Location and weather + Setup + About |
| `res/NetLink.xml`, `res/NetLink.manifest` | screens 800 / 810 / 820 / 830 / 840 / 850 / 860 / 870 / 900 / 920, Etch id 413 |
| `tools/screen_review.py` | sheet of the main screens in the emulator, compared with `docs/img/netlink-screen-0.3.0.png` |
| `tools/emu-coding.sh` | emulator-only stand-in for `sysetshellevo` (`coding_shell=`), values in `/dev/shmem/emu-coding` |
| `tests/` | `core_host.c`, `setup_host.c` (CLIs for the pure functions), `test_netlink.py`, `test_setup.py`, `test_setup_run.py` |

`./build.sh` builds everything and stages the plugin folder in `../../packages/NetLink` (NetLink, netlink-qnx,
xml, manifest, images, version.txt) for Deck (`deck_client.py install`) and `nbt_apps.SshBootstrap`.

## How the check works

For every stack (`/dev/socket` and every `/<prefix>/dev/socket`, chosen with `SOCK=`): route (UDP connect to
`route_probe` + getsockname) -> DNS -> TCP:80 -> `GET http://ip-api.com/json`. The first stack where all of it
works is "where the internet is". DNS: the system resolver, then our own UDP query to each of `dns=` (default
`160.48.199.3,1.1.1.1,8.8.8.8`); the one that worked is tried first next time. The plugin starts the daemon when
the HMI starts, since other apps read the capability `/dev/shmem/nbte/internet`. The daemon writes
`/dev/shmem/netlink/{screen.txt,setup.txt,netlink.log,netlink.pid,wifi.txt}`; the plugin reads them once a second
while a screen is open; Check now creates `/dev/shmem/netlink/refresh`. A check every 300 s (60 s when offline),
and right away when Setup needs one.

## The head unit's Wi-Fi (name + password)

NBT Evo never shows its access point password. **Where it is stored is not known yet** (no hostapd / uaputl / wpa
files in the emulator image), so the reader takes its sources from `wifi_sources=` in `netlink.conf`, separated by
`;`, the first one with a password wins:

- `file:PATH`: read a config;
- `cmd:PATH ARGS`: run a query tool without a shell (e.g. `uaputl sys_config`) and parse its output (max 3 s);
- `scan:DIR`: look through files named like wlan / wifi / uap / hostapd / wpa / hotspot / wireless / softap, up to
  3 levels (skips `net`, `dev`, `proc`; at most 400 files, 5 s).

It understands `key=value`, `key = value`, `key: value`, `<key>value</key>`, `"key": "value"` with keys such as
`ssid` / `uap_ssid`, `passphrase` / `wpa_passphrase` / `psk` / `password`. What was tried is in
`/dev/shmem/netlink/wifi.txt` and `netlink.log` (without the password). Default list: `WIFI_DEFAULT_SOURCES` in
`src/netlink.c`. On the first car visit (SSH, read only) find the real place, e.g.
`find /etc /var/opt /mnt -name '*uap*' -o -name '*wlan*' -o -name '*hostapd*'`, and put it first in `wifi_sources=`.

## netlink.conf (next to netlink-qnx in the plugin folder, optional)

```
dns=160.48.199.3,1.1.1.1,8.8.8.8   # UDP DNS servers (ip[:port]) after the system resolver
dns_system=1                       # 0 = do not try gethostbyname
stack=/idrive                      # only this stack (default = /dev/socket)
lat=50.45                          # manual place (with lon), name=Home
lon=30.52
gps_file=/dev/shmem/gps.nmea       # NMEA $xxRMC/$xxGGA or "lat,lon"
refresh=300                        # s between checks (min 30); retry=60 when offline
max_tries=10                       # offline checks in a row, then it waits for Check now (0 = keep trying)
wifi_sources=file:/etc/x.conf;cmd:/usr/sbin/uaputl sys_config;scan:/etc
geo_host=ip-api.com  weather_host=api.open-meteo.com  weather2_host=wttr.in  http_port=80  route_probe=1.1.1.1

# Setup (defaults shown)
coding_shell=/opt/sys/bin/sysetshellevo   # coding shell (stdin: getc / setc / store / dumpc / caflist / exit)
pan_param=PAN_PROFILE                     # coding parameter of the PAN profile
pan_on_value=                             # "on" value; empty = derived from the "off" one, else from caflist
coding_timeout=20                         # s for one coding shell run
bt_iface=pan                              # Bluetooth PAN interface prefix
wifi_iface=sta,mlan,wlan                  # Wi-Fi client interface prefixes
wpa_supplicant=/opt/conn/bin/wpa_supplicant
pf_anchor_bt=filter_BT1
pf_anchor_wifi=filter_USB
usb_sock=/nbte                            # io-pkt prefix of the ESP32 USB stack
usb_instance=5
esp_addr=192.168.7.1  esp_port=80  esp_path=/nbte/hotspot   # where the ESP32 takes the hotspot (POST ssid=&psk=)
tool_dir=                                 # tests only: take every system tool from this folder
```

## Tests

```bash
cd apps
python3 -m unittest NetLink.tests.test_netlink NetLink.tests.test_setup NetLink.tests.test_setup_run   # 52 tests
NetLink/build/netlink-host once --state /tmp/nl                                                        # a real check from the Mac
```

- `test_netlink` (25): JSON, DNS, HTTP, NMEA, screen format, Wi-Fi formats, and the whole daemon with a fake DNS +
  HTTP on 127.0.0.1 (once, fallbacks, manual place, gps_file, offline, serve -> refresh -> stop, the password never
  in the log).
- `test_setup` (24): the steps of every path and the parsers (ifconfig, pidin, pfctl, coding output, USB scan,
  wpa.conf, form encoding, speller Parcels including Cyrillic and surrogate pairs).
- `test_setup_run` (3): the real daemon walks the Bluetooth path end to end against fake tools (coding shell,
  ifconfig, dhcp.client, pfctl, pidin) and a web server behind a fake firewall: nothing written before Change the coding,
  backup 0600, restart, DHCP, pf rule, Done, Start over restores the anchor, Undo the coding change; a write that does not
  stick is rolled back; the hotspot is saved 0600.

## Emulator

Internet in the emulator exists only on the `/idrive` stack (ecm0 160.48.199.225, gateway .253, QEMU DNS
160.48.199.3); the default stack has only lo0, so the daemon walks the stacks itself.

- `python3 tools/dev.py NetLink`: build, hot deploy, the screen sheet check, the host tests (~4 min).
- Setup against the emulator: copy `tools/emu-coding.sh` into the plugin folder and put
  `coding_shell=/var/opt/hmi/data/ID5/Plugins/NetLink/emu-coding.sh` into `netlink.conf`
  (the real `sysetshellevo` hangs there without its coding backend). Checked in the emulator: Bluetooth path ->
  Change the coding -> backup + write + read-back; a write that did not stick rolled back; Undo the coding change; the four
  path buttons (combinedAction: request + screen); Choose the hotspot (list or Type the name) -> password -> saved 0600 -> back on 850.
- pf in the emulator is the firmware's (enabled, anchors `filter_BT1` / `filter_USB` ... present): the daemon's
  sequence `-s rules` (empty anchor = rc 0) -> `-f` with `pass quick on pan0 all` (shown back verbatim) -> `-F rules`
  works on it as expected.
- The emulator has no `pan0` and no Wi-Fi client interface: those steps stop at "iPhone connected" / "No Wi-Fi
  client found". ESP-USB needs a second QEMU usb-net device (to do).
- `/dev/shmem` on QNX 6.5 has no `rename()`: tools that write there must overwrite in place.

## ESP32 over USB serial (the working path)

The ESP32 board (`esp32/`, firmware 1.1.0+) joins the phone hotspot and routes IP for the head unit over its USB
serial chip; no SSH and no coding change are needed.

- NetLink finds the board in `usb` output (vendor 0x10c4 CP210x, 0x1a86 CH34x, 0x0403 FTDI) and starts
  `devc-serusb -E -F -b921600` (raw mode) -> `/dev/serusbN`.
- It starts the io-pkt stack `/nbte`, creates `tun0` there: head unit 192.168.7.2, ESP32 192.168.7.1 (/30), default
  route to the ESP32. DNS is our own UDP queries to 1.1.1.1 / 8.8.8.8, so no DHCP is needed.
- `netlink-qnx slip --tty /dev/serusbN --tun <tun>` pumps packets: SLIP frames with a kind byte (`P` IPv4 packet,
  `C` command, `R` reply ending in ` *XX`, `L` RaceChrono line, `D` NDK1 datagram).
- The hotspot name and password go to the board as `wifi "SSID" "PASS"` (file `esp-cmd`, 0600, deleted once sent;
  the password is never logged). The board keeps them in its flash and NATs the link to Wi-Fi.
- While it is not online the pump asks `status` every 10 s and `scan` every 60 s. The status line shows
  "ESP32 online <ip>", "ESP32 joining the hotspot...", "ESP32 does not see <ssid>" or "Seen: <networks>" (strongest
  first), so a wrong hotspot name is visible on the car screen.
- Checked on the bench (laptop as the head unit): ping, UDP and DNS through the board's NAT. Still to check on the
  car: the tun device path under the `/nbte` stack (`slip_tun=` in `netlink.conf` overrides it).

## What does not work (yet)

- **The head unit as a Wi-Fi client: impossible.** The Wi-Fi chip runs only the head unit's own access point (`uap0`)
  and Wi-Fi Direct (`wfd0`); the firmware has no station interface, so the `wifi` path cannot join a hotspot.
  Use the ESP32 instead.
- **Bluetooth PAN (`bt-phone`, `esp-bt`): the plan failed.** No public report confirms internet over Bluetooth PAN on
  NBT / NBT EVO: the known successes (forums, 2013-2017) are CIC cars, where the phone's data went through the
  Combox for BMW Live and the browser. `PAN_PROFILE` exists in the NBT Evo coding, but it does not survive a restart
  and nothing shows the head unit itself routing IP over it. Found on the car (ID6, `sysetshellevo`):
  - `getc PAN_PROFILE` prints a block (`NAME: TELEFON_TELEMATIK_ONLINE`, `FUNC: PAN_PROFILE`, `VALUE: NICHT_AKTIV`);
    the write is `setc TELEFON_TELEMATIK_ONLINE.PAN_PROFILE=AKTIV` + `store`; `caflist` lists `...AKTIV=0x01`.
  - The value reads back as written, but a hard head unit restart puts it back to `NICHT_AKTIV`.
  - The Bluetooth stack (`/opt/conn/bin/scp`) reads the coding only when it starts; restarting it alone breaks
    pairing until the head unit restarts.
  - Not tried, only if a confirmation turns up: bus sleep after `store`, or owner coding (E-Sys / BimmerCode) and a
    check that `pan0` appears. The Bluetooth paths stay on the Setup screen and in the code, but do not work on the car.
- **A USB Wi-Fi dongle:** the firmware has no USB Wi-Fi driver (only `devn-asix`, `devn-smsc9500`, `devnp-ecm`,
  `devnp-usbdnet` and the built-in Ethernet ones), so a stock dongle will not work. A pocket router that shows up
  as USB Ethernet (ECM / RNDIS) would.
- **A USB 4G/5G modem:** possible when the modem presents itself as **CDC-ECM** (driver `devnp-ecm`, the same
  one `esp-usb` uses for ECM boards) or RNDIS (`devnp-usbdnet`, untested). Many modems can be switched to ECM mode
  (often an AT command such as `AT+QCFG="usbnet",1` on Quectel). There is no `pppd` on the head unit, so modems that
  only offer a PPP/serial modem interface will not work. Not tried yet.

## On the real car (still to check)

- DNS: `opt/conn/etc/resolv.conf` points to BMW's internal `10.74.83.22`, hence our own UDP queries.
- GPS: no exported position source found yet; the place comes from the IP until `gps_file=` is known.
- TLS: the firmware has OpenSSL 1.0.1l and libcurl 7.44; HTTPS can come later (CA store unknown).
