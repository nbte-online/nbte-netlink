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

## Status (2026-12-26)

- Works on the car: internet through an ESP32 board sharing an iPhone hotspot: "Internet: OK", Weather updated.
- Does not work: internet from an iPhone over the USB cable. The test took the head unit down with 0.5.0 and again
  with 0.5.3, which also took the test up at every start, so iDrive kept restarting until the iPhone was unplugged.
  The cause is unknown. Since 0.5.4 the test is off and never resumes by itself.
- Bluetooth failed on the car. Direct Wi-Fi failed too: the head unit makes a Wi-Fi client interface (`wcl0`) only when
  `WLAN_CLIENT` is coded, and it was not. The path is back for cars where that interface exists; not checked on a car yet.
- The ESP32 board over USB is slow on the car, about 20 KB/s. Since 0.5.5 the log says every 5 minutes how many packets
  came damaged over the serial link and the best speed seen, to find out where the speed goes.
- LTE USB modem, not checked on the car. Up to 0.5.5 NetLink did not name the USB bus, so a stick on the head unit's
  second USB controller could not be attached. Since 0.5.6 it does, and the log lists the USB devices and the modem status.

## Setup

Internet → Setup offers three choices and a fourth one in the lab.

| Path | Key | What to connect |
|---|---|---|
| ESP32 via USB | `esp-usb` | ESP32 with firmware that shares a phone hotspot |
| iPhone Wi-Fi hotspot, after one coding change | `wifi-client` | nothing; the phone shares its hotspot |
| LTE USB modem | `lte-usb` | USB stick in HiLink router mode with CDC-ECM and gateway `192.168.8.1` |
| iPhone via USB (test), off by default | `usb-setup` | iPhone with Personal Hotspot enabled |

**iPhone Wi-Fi hotspot** needs an interface from `wifi_iface=` (default `wcl,sta,mlan,wlan`). The stock service creates
`wcl0` only when `WLAN_CLIENT` is coded active. Without it the first step offers **Change the coding**. NetLink writes only
after you press it: it waits until the unit is ready to store (`FullyOperable`), saves the whole coding group in
`/var/opt/netlink/backups`, writes the one value and compares the change numbers to see whether it was really stored. If
not, it puts the old value back. Then restart the head unit. If the change is gone after the restart, NetLink says so and
E-Sys remains. **Undo the coding change** writes the old value back. Not proven on a car yet.

Then press **Choose the hotspot**: a list of the networks in the air, strongest first. Pick yours and type only its
password (**Type the name** is for a hidden one). On the iPhone turn on Personal Hotspot and **Maximize Compatibility**.
NetLink starts the unit's `wpa_supplicant -D wext`, opens the firewall for the interface and asks for an address. In
0.5.5-0.5.7 the menu button of this path did nothing; use 0.5.8 or later.

Bluetooth failed on the car. A selection of Bluetooth or Wi-Fi saved by an old version is ignored.

For ESP32, press **Choose the hotspot**, select a network or **Type the name**, then enter the password.
**All steps** shows the full sequence. **Try again** repeats the check.

### iPhone via USB (test)

**Off since 0.5.4: it can restart iDrive.** `usb_phone_test=1` in `netlink.conf` brings the button back. Then:

- One variant runs at a time. The next one starts only after **Try again**.
- Before a variant starts, its letter is saved to `/var/opt/netlink/usb-trying`. If iDrive restarts in the middle,
  NetLink finds the letter, bars this variant for good (`usb-crashed`) and starts nothing by itself. Switching the
  ignition off during an attempt, or in the first two minutes of a working link, bars the variant too: delete
  `usb-crashed` to try it again.
- After each failed variant NetLink checks that the USB service still answers. If it does not, the test ends.
- The report is kept in `/var/opt/netlink/usb-setup.txt` and copied back for Diag after a restart.

Connect the iPhone to the car by USB, unlock it, tap **Trust** and enable **Personal Hotspot**.
For this test turn off wired CarPlay for this car on the iPhone under **Settings > General > CarPlay**.
CarPlay can switch USB roles and take the connection. A tries NCM and C tries ECM, both on the own stack `/nbte`.
E runs our own ipheth driver. Allow about 20 seconds per driver attempt.

B (NCM on the head unit's main stack, the one stock CarPlay uses) and D (switching the iPhone USB mode)
are lab only since 0.5.1: they run only with `usb_risky=1` in `netlink.conf`. In the car the setup shows them
as skipped, and a saved B or D from an older version is ignored.

- D (lab only) switches USB modes in order 3, 5, 4. After each switch it waits 10 seconds and retries A if the phone
  reappears. It advances only if no interface appeared. On failure or reset it tries to restore the initial
  mode (1). For a noninitial reply the exact mode is unknown, so it tries 5. A working link stays in its mode.
  Use `netlink-qnx usbmode 0` to query, or 1–5 to switch (initial, Valeria, NCM, Ethernet + NCM, direct NCM).
- E runs `netlink-qnx ipheth --tun /nbte/dev/tun0 --state DIR` with legacy Ethernet framing, DHCP and ARP.
  The daemon configures the tunnel and default route. `ipheth-status` shows carrier, a three-byte MAC prefix,
  DHCP state and packet counters. The minimal client acquires a lease without renewal.

D and E need `libusbdi.so.2` at runtime. Neither has been tested in a car.
Diag contains `usb-setup.txt` with USB interface classes and results, excluding the serial number.
When the test is chosen again, NetLink tries the last successful variant first.

### LTE USB modem

Examples include Brovi E3372-325 (`3566:2001`) and Huawei E3372h HiLink (`12d1:14db` or `12d1:155e`).
If no USB device appears, check the port and connection. If a device appears without CDC-ECM,
check that the stick is in HiLink mode.

The daemon attaches devnp-ecm to the main io-pkt stack, brings up `ecm0`, adds `pass quick on ecm0 all`
to the `filter_USB` anchor and then starts DHCP. After 10 seconds without an address it sets `192.168.8.100/24`.
With either address it adds a default route via `192.168.8.1` and checks internet access.
**Start over** clears the choice, removes LTE changes and restores the previous anchor rules.

What the car sees is on the Setup screen: the steps, the address, and a line from the stick's own status page
(`LTE: connected, signal 4/5, <operator>`, or `no SIM`, `no signal`). The car has one USB port, so with another
path chosen (or none) a stick in the port is still shown: `LTE stick in the USB port: choose LTE USB modem`, or
`USB modem, not in HiLink mode`. A phone on the port for CarPlay is not taken for a modem.

The link comes back by itself, without the screen: when the stick is pulled, restarts or loses signal, NetLink
sees it within seconds, attaches it again when it reappears and retries the address and route every 30 seconds.

The main screen and Setup show SIM and connection status, signal and operator. The daemon reads HiLink
over HTTP GET at `192.168.8.1` using `/api/webserver/SesTokInfo`, `/api/monitoring/status`
and `/api/net/current-plmn`. The internet check works independently of API availability.

### Persistence

At HMI startup the daemon reapplies the saved path automatically, even with the screen closed.
The choice and hotspot details live in `/var/opt/netlink/setup.conf`, backups in
`/var/opt/netlink/backups/` (directories 0700, files 0600). If the new configuration is missing, the daemon
copies the old `setup.conf` and backups from the plugin folder or, when an App Installer older than 1.6.0 has
already replaced that folder, from its newest backup `/var/opt/nbtdeck/backup/NetLink.<stamp>/` that holds a
`setup.conf`. Only without either is the connection set up again. Future replacements of the plugin folder leave
this data intact. Host tests can set `data_dir` and `deck_backup` in `netlink.conf`.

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
| `src/nl_setup.[ch]` | Setup steps of both USB paths and parsers of tool output (ifconfig, pidin, pfctl, coding, USB), form encoding, speller text |
| `src/nl_setup_run.[ch]` | the daemon side of Setup: probes, actions, coding write with backup / verify / rollback, pf, requests |
| `src/nl_net.h` | QNX 6.5 sockets (BSD `sin_len`, `SO_ERROR 0x1007`) / host sockets |
| `src/netlink_app.cpp` | HMI plugin `libNetLink.so` (file `NetLink`): summary + Check now + Network + Location and weather + Setup + About |
| `res/NetLink.xml`, `res/NetLink.manifest` | screens 800 / 810 / 820 / 830 / 840 / 850 / 860 / 870 / 900 / 920, Etch id 413 |
| `tools/screen_review.py` | sheet of the main screens in the emulator, compared with `docs/img/netlink-screen-0.3.0.png` |
| `tools/emu-coding.sh` | emulator-only stand-in for `sysetshellevo` (`coding_shell=`), values in `/dev/shmem/emu-coding.*` |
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
usb_sock=/nbte                            # io-pkt prefix of the ESP32 USB stack
usb_instance=5
esp_addr=192.168.7.1  esp_port=80  esp_path=/nbte/hotspot   # where the ESP32 takes the hotspot (POST ssid=&psk=)
tool_dir=                                 # tests only: take every system tool from this folder
```

## Tests

Run `python3 tools/test.py NetLink` from the repository root to test network requests, screens, USB, HiLink XML,
migration, startup, DHCP, static addressing and reset with local fakes. LTE still needs testing on the car.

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

## Contact

Questions, ideas, bug reports: info@nbte.online. Install the apps on your car: [nbte.online](https://nbte.online).
