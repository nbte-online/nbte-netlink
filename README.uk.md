# NetLink: екран «Internet» і налаштування інтернету для NBT Evo (ID6)

![Екран Internet](screenshot.png)

iDrive-застосунок у меню **ConnectedDrive** (рядок «Internet» після «Vehicle Apps», те саме розміщення, що й
Terminal з ID6Term: `insertStateID="50" insertAfterFocusID="7514"`). English version: [README.md](README.md).

Головний екран показує:

1. чи є інтернет, яким io-pkt стеком / інтерфейсом (`default`, `/idrive` …) і з якою локальною адресою;
2. яким DNS вдалося резолвити (системний резолвер, `160.48.199.3 (udp)`, `1.1.1.1 (udp)` …), час DNS і TCP;
3. де авто і звідки це відомо (`manual` з конфіга, `GPS` з файлу, інакше `IP` через ip-api.com), публічну IP;
4. погоду там (open-meteo.com, запасний wttr.in): температура, стан, вітер, вологість, час оновлення;
5. **Wi-Fi самого блоку** (точка доступу uap0, 172.16.224.1): назву і пароль, якщо знайдено (див. нижче);
6. рядок стану: «Updated HH:MM (джерело), next in N min»;
7. **Setup**: заводить інтернет в авто «під ключ» (див. нижче).

Сама перевірка лише читає. Трафік звичайний HTTP (TLS на блоці поки нема), координати округлюються до 0.01°,
User-Agent `NetLink/0.1`, особистих даних у запитах немає.

## Setup: чотири шляхи

Setup → «How does the internet come in?»:

| Кнопка | Ключ | Кроки, які проходить демон |
|--------|------|----------------------------|
| iPhone via Bluetooth | `bt-phone` | PAN-профіль у кодуванні → iPhone під'єднано (`pan0`) → адреса від iPhone (DHCP) → фаєрвол відкрито для лінку → інтернет. **На авто провалився** (див. нижче) |
| iPhone Wi-Fi hotspot | `wifi` | назва і пароль хотспоту → під'єднано до хотспоту (wpa_supplicant) → адреса → фаєрвол → інтернет. **На авто не працює**: у блока немає Wi-Fi-клієнта (див. нижче) |
| ESP32 via USB | `esp-usb` | ESP32 у USB авто (USB-serial CP210x/CH34x/FTDI або CDC-ECM) → USB-мережа працює (io-pkt стек `/nbte`, `tun0` + SLIP-насос для serial) → адреса → назва і пароль хотспоту → ESP32 знає хотспот → інтернет. **Робочий шлях** (див. нижче) |
| ESP32 via Bluetooth | `esp-bt` | PAN-профіль у кодуванні → ESP32 під'єднано (`pan0`, ESP32 як NAP) → адреса від ESP32 → фаєрвол → інтернет. **На авто провалився** (див. нижче) |

Екран Setup (850) — це покроковий майстер: заголовок із поточним кроком ("Step 2/5: Connect the iPhone" або
"Done: the internet works"), два рядки «що робити зараз» і **лише та кнопка, яка потрібна на цьому кроці**:

| Стан кроку | Кнопка |
|------------|--------|
| PAN вимкнено в кодуванні (Bluetooth-шляхи) | **Change the coding** |
| хотспот ще не відомий або йде під'єднання (Wi-Fi; неправильний пароль можна ввести знову) | **Choose the hotspot** |
| кодування не прочиталось або перевірка інтернету не пройшла | **Try again** |
| користувач робить щось поза екраном (спарює телефон, вставляє ESP32) або демон працює сам | немає |

Завжди є: **All steps** (860, рядки кроків: `ok` зроблено, `>>` поточний, `--` попереду) і **Start over**.
**Undo the coding change** видно лише коли є `backups/pan-before.txt`. Поки демон не прийняв щойно обраний шлях,
заголовок каже "Checking..." (текст попереднього шляху не показується). Якщо демон упав, поки екран відкритий,
плагін піднімає його знову протягом ~10 с. Кнопки:

- **Change the coding**: «так» користувача на єдину постійну зміну, запис PAN у кодування (тільки Bluetooth-шляхи;
  екран каже "Needs one coding change (PAN). Backed up first, can be undone"). Демон
  робить бекап усього кодування (`dumpc` → `<плагін>/backups/coding-<час>.txt`, 0600; значення PAN до першого
  запису → `backups/pan-before.txt`, не перезаписується), пише `setc <GROUP>.PAN_PROFILE=<on>` + `store` (групу бере з `getc`), читає назад і
  повертає старе значення, якщо запис не взявся. До цього натискання нічого не пишеться, і нічого не пишеться, якщо
  поточне значення не вдалося прочитати. Після запису екран каже: перезавантажити блок (утримати ручку гучності ~30 с).
- **Choose the hotspot** (0.3.4): на шляху через ESP32 — список мереж, які бачить ESP32 (останній `scan`,
  найсильніші першими, до 6; стан 920): обираєш мережу і вводиш лише пароль. **Type the name** відкриває рідний speller
  HMI (RHMI `<input>`, стани 870 назва → 900 пароль) для будь-якої іншої, і це єдиний спосіб на шляху Wi-Fi. Коли ESP32
  вже звітує `wifi=up`, крок хотспота вважається виконаним. Текст іде демону через
  `setup-request` (0600) і зберігається в `<плагін>/setup.conf` (0600). Пароль ніколи не потрапляє в лог.
- **Try again**: запит `retry`, дія поточного кроку одразу (без очікування таймера повтору).
- **Start over**: зупиняє наші wpa_supplicant / dhcp.client / стек `/nbte`, повертає pf-якорі як були,
  забуває шлях.
- **Undo the coding change**: записує `pan-before.txt` назад (з тією ж перевіркою читанням).

В емуляторі штатна coding shell зависає; `sh work/emu-fake-coding.sh [off|on|remove]` підставляє демону фейкову
(тільки в RAM), щоб пройти кроки кодування на екрані.

Усе, крім запису кодування, **тільки runtime**: dhcp.client, wpa_supplicant, io-pkt стек `/nbte`, наше правило
`pass quick on <iface> all` у pf-якорі (`filter_BT1` для Bluetooth, `filter_USB` для Wi-Fi / USB; оригінальні
правила зберігаються в `<state>/pf-<anchor>.orig` і повертаються при Reset). Після перезавантаження блоку демон
читає `setup.conf` і проходить обраний шлях знову.

Інтерфейс між плагіном і демоном (`src/nl_setup_run.h`): плагін пише один запит на файл у
`/dev/shmem/netlink/setup-request` (`path <key>`, `confirm`, `hotspot\n<назва>\n<пароль>`, `reset`,
`restore-coding`); демон пише екран у `/dev/shmem/netlink/setup.txt` (10 рядків: заголовок, 6 кроків, 2 підказки,
стан) і RAM-маркер `coding-written`.

### Parcel-и speller-а (знайдено в емуляторі)

`<input>` шле кожну клавішу в свій `action`, а весь текст по OK у `resultAction`. Parcel: 2 байти заголовка
(`02 cc` клавіша, `02 cd` результат), big-endian u16 кількість і стільки UTF-16BE одиниць; клавіша видалення
приходить текстом `del`. `nl_speller_text()` перетворює це на UTF-8. OK speller не закриває: застосунок сам
відкриває наступний стан (`triggerEvent`; працює для дочірнього стану і для повернення до предка, але не для
«онука»).

## Склад

| Файл | Що це |
|------|-------|
| `src/netlink.c` | демон `netlink-qnx` (`serve` / `once` / `stop` / `status`), хост-збірка `build/netlink-host` |
| `src/nl_core.[ch]` | чисті функції: мінімальний JSON-парсер, DNS-пакети, HTTP (chunked), NMEA, Wi-Fi-конфіги, текст екрана |
| `src/nl_sys.[ch]` | файли, лог, процеси (`spawn` на QNX, fork/exec на хості), запуск з таймаутом |
| `src/nl_setup.[ch]` | кроки чотирьох шляхів і парсери виводу утиліт (ifconfig, pidin, pfctl, кодування, USB), form-кодування, текст speller-а |
| `src/nl_setup_run.[ch]` | демонна частина Setup: проби, дії, запис кодування з бекапом / перевіркою / відкатом, pf, запити |
| `src/nl_net.h` | сокети QNX 6.5 (BSD `sin_len`, `SO_ERROR 0x1007`) / системні на хості |
| `src/netlink_app.cpp` | HMI-плагін `libNetLink.so` (файл `NetLink`): підсумок + Check now + Network + Location and weather + Setup + About |
| `res/NetLink.xml`, `res/NetLink.manifest` | екрани 800 / 810 / 820 / 830 / 840 / 850 / 860 / 870 / 900 / 920, Etch id 413 |
| `tools/screen_review.py` | аркуш головних екранів в емуляторі, порівняння з `docs/img/netlink-screen-0.3.0.png` |
| `tools/emu-coding.sh` | тільки для емулятора: заміна `sysetshellevo` (`coding_shell=`), значення в `/dev/shmem/emu-coding` |
| `tests/` | `core_host.c`, `setup_host.c` (CLI до чистих функцій), `test_netlink.py`, `test_setup.py`, `test_setup_run.py` |

`./build.sh` збирає все й кладе теку плагіна в `../../packages/NetLink` (NetLink, netlink-qnx, xml, manifest,
картинки, version.txt) для Deck (`deck_client.py install`) і `nbt_apps.SshBootstrap`.

## Як працює перевірка

Для кожного стека (`/dev/socket` і кожен `/<prefix>/dev/socket`, вибір через `SOCK=`): маршрут (UDP connect до
`route_probe` + getsockname) → DNS → TCP:80 → `GET http://ip-api.com/json`. Перший стек, де все пройшло, і є «через
що інтернет». DNS: системний резолвер, потім власний UDP-запит до кожного з `dns=` (типово
`160.48.199.3,1.1.1.1,8.8.8.8`); той, що спрацював, далі пробується першим. Плагін запускає демон уже при старті
HMI, бо інші застосунки читають capability `/dev/shmem/nbte/internet`. Демон пише
`/dev/shmem/netlink/{screen.txt,setup.txt,netlink.log,netlink.pid,wifi.txt}`; плагін читає їх раз на секунду, поки
відкрито екран; Check now створює `/dev/shmem/netlink/refresh`. Перевірка кожні 300 с (без мережі кожні 60 с) і
одразу, коли її просить Setup.

## Wi-Fi блоку (назва + пароль)

NBT Evo ніде не показує пароль своєї точки доступу. **Де він лежить, поки невідомо** (в образі емулятора немає
файлів hostapd / uaputl / wpa), тому читалка бере джерела з `wifi_sources=` у `netlink.conf`, через `;`, перше
джерело з паролем виграє:

- `file:ШЛЯХ`: прочитати конфіг;
- `cmd:ШЛЯХ АРГУМЕНТИ`: запустити утиліту без shell (напр. `uaputl sys_config`) і розібрати вивід (макс. 3 с);
- `scan:ТЕКА`: переглянути файли з назвами на wlan / wifi / uap / hostapd / wpa / hotspot / wireless / softap,
  до 3 рівнів (не заходить у `net`, `dev`, `proc`; до 400 файлів, 5 с).

Розуміє `key=value`, `key = value`, `key: value`, `<key>value</key>`, `"key": "value"` з ключами на кшталт
`ssid` / `uap_ssid`, `passphrase` / `wpa_passphrase` / `psk` / `password`. Що пробувалось, видно в
`/dev/shmem/netlink/wifi.txt` і `netlink.log` (без пароля). Типовий список: `WIFI_DEFAULT_SOURCES` у
`src/netlink.c`. На першому візиті до авто (SSH, тільки читання) знайти справжнє місце, напр.
`find /etc /var/opt /mnt -name '*uap*' -o -name '*wlan*' -o -name '*hostapd*'`, і поставити першим у `wifi_sources=`.

## netlink.conf (поруч з netlink-qnx у теці плагіна, необов'язковий)

```
dns=160.48.199.3,1.1.1.1,8.8.8.8   # UDP DNS-сервери (ip[:port]) після системного резолвера
dns_system=1                       # 0 = не пробувати gethostbyname
stack=/idrive                      # тільки цей стек (default = /dev/socket)
lat=50.45                          # ручне місце (разом з lon), name=Дім
lon=30.52
gps_file=/dev/shmem/gps.nmea       # NMEA $xxRMC/$xxGGA або "lat,lon"
refresh=300                        # с між перевірками (мін. 30); retry=60 без мережі
max_tries=10                       # стільки перевірок поспіль без мережі, далі чекає Check now (0 = без кінця)
wifi_sources=file:/etc/x.conf;cmd:/usr/sbin/uaputl sys_config;scan:/etc
geo_host=ip-api.com  weather_host=api.open-meteo.com  weather2_host=wttr.in  http_port=80  route_probe=1.1.1.1

# Setup (показано типові значення)
coding_shell=/opt/sys/bin/sysetshellevo   # coding shell (stdin: getc / setc / store / dumpc / caflist / exit)
pan_param=PAN_PROFILE                     # параметр кодування PAN-профілю
pan_on_value=                             # значення «on»; порожнє = виводиться з «off», інакше з caflist
coding_timeout=20                         # с на один запуск coding shell
bt_iface=pan                              # префікс інтерфейсу Bluetooth PAN
wifi_iface=sta,mlan,wlan                  # префікси інтерфейсу Wi-Fi-клієнта
wpa_supplicant=/opt/conn/bin/wpa_supplicant
pf_anchor_bt=filter_BT1
pf_anchor_wifi=filter_USB
usb_sock=/nbte                            # io-pkt префікс USB-стека ESP32
usb_instance=5
esp_addr=192.168.7.1  esp_port=80  esp_path=/nbte/hotspot   # куди ESP32 приймає хотспот (POST ssid=&psk=)
tool_dir=                                 # тільки тести: брати всі системні утиліти з цієї теки
```

## Тести

```bash
cd apps
python3 -m unittest NetLink.tests.test_netlink NetLink.tests.test_setup NetLink.tests.test_setup_run   # 52 тести
NetLink/build/netlink-host once --state /tmp/nl                                                        # справжня перевірка з Mac
```

- `test_netlink` (25): JSON, DNS, HTTP, NMEA, формат екрана, Wi-Fi-формати і весь демон з фейковим DNS + HTTP на
  127.0.0.1 (once, запасні варіанти, ручне місце, gps_file, офлайн, serve → refresh → stop, пароль ніколи не в лозі).
- `test_setup` (24): кроки кожного шляху і парсери (ifconfig, pidin, pfctl, вивід кодування, USB, wpa.conf,
  form-кодування, Parcel-и speller-а з кирилицею і сурогатними парами).
- `test_setup_run` (3): справжній демон проходить Bluetooth-шлях від початку до кінця на фейкових утилітах
  (coding shell, ifconfig, dhcp.client, pfctl, pidin) і веб-сервері за фейковим фаєрволом: до Change the coding нічого не
  пишеться, бекап 0600, перезавантаження, DHCP, pf-правило, Done, Start over повертає якір, Undo the coding change; запис,
  що не взявся, відкочується; хотспот зберігається 0600.

## Емулятор

Інтернет в емуляторі є лише на стеку `/idrive` (ecm0 160.48.199.225, шлюз .253, DNS QEMU 160.48.199.3); на
default-стеку тільки lo0, тож демон сам перебирає стеки.

- `python3 tools/dev.py NetLink`: збірка, hot deploy, перевірка аркуша екранів, хост-тести (~4 хв).
- Setup в емуляторі: скопіювати `tools/emu-coding.sh` у теку плагіна і вписати
  `coding_shell=/var/opt/hmi/data/ID5/Plugins/NetLink/emu-coding.sh` у `netlink.conf` (справжній `sysetshellevo`
  там зависає без свого бекенда). Перевірено в емуляторі: Bluetooth-шлях → Change the coding → бекап + запис + перевірка
  читанням; запис, що не взявся, відкочено; Undo the coding change; чотири кнопки шляхів (combinedAction: запит +
  екран); Choose the hotspot (список або Type the name) → пароль → збережено 0600 → назад на 850.
- pf в емуляторі той, що в прошивці (увімкнений, є якорі `filter_BT1` / `filter_USB` …): послідовність демона
  `-s rules` (порожній якір = rc 0) → `-f` з `pass quick on pan0 all` (виводиться назад дослівно) → `-F rules`
  працює на ньому як очікувано.
- В емуляторі немає `pan0` і Wi-Fi-клієнта: ці кроки зупиняються на «iPhone connected» / «No Wi-Fi client found».
  Для ESP-USB потрібен другий usb-net пристрій у QEMU (зробити).
- `/dev/shmem` у QNX 6.5 не має `rename()`: утиліти, що пишуть туди, мають перезаписувати на місці.

## ESP32 через USB serial (робочий шлях)

Плата ESP32 (`esp32/`, прошивка 1.1.0+) під'єднується до хотспоту телефона і маршрутизує IP для блока через свій
USB-serial чип; ні SSH, ні зміни кодування не треба.

- NetLink знаходить плату у виводі `usb` (vendor 0x10c4 CP210x, 0x1a86 CH34x, 0x0403 FTDI) і запускає
  `devc-serusb -E -F -b921600` (raw-режим) → `/dev/serusbN`.
- Піднімає io-pkt стек `/nbte`, створює там `tun0`: блок 192.168.7.2, ESP32 192.168.7.1 (/30), маршрут за
  замовчуванням на ESP32. DNS — наші власні UDP-запити до 1.1.1.1 / 8.8.8.8, тож DHCP не потрібен.
- `netlink-qnx slip --tty /dev/serusbN --tun <tun>` качає пакети: SLIP-кадри з байтом типу (`P` IPv4-пакет,
  `C` команда, `R` відповідь із ` *XX` у кінці, `L` рядок RaceChrono, `D` датаграма NDK1).
- Назва і пароль хотспоту йдуть на плату як `wifi "SSID" "PASS"` (файл `esp-cmd`, 0600, видаляється після
  відправки; пароль ніколи не логується). Плата зберігає їх у своїй флеш-пам'яті й робить NAT з лінку у Wi-Fi.
- Поки плата не онлайн, насос питає `status` кожні 10 с і `scan` кожні 60 с. Рядок статусу показує
  «ESP32 online <ip>», «ESP32 joining the hotspot...», «ESP32 does not see <ssid>» або «Seen: <мережі>» (найсильніші
  першими), тож помилку в назві хотспоту видно на екрані авто.
- Перевірено на стенді (ноутбук замість блока): ping, UDP і DNS через NAT плати. Ще перевірити в авто: шлях до
  tun-пристрою під стеком `/nbte` (перевизначається `slip_tun=` у `netlink.conf`).

## Що не працює (поки)

- **Блок як Wi-Fi-клієнт: неможливо.** Wi-Fi-чип працює лише як власна точка доступу блока (`uap0`) і Wi-Fi Direct
  (`wfd0`); у прошивці немає station-інтерфейсу, тож шлях `wifi` не може під'єднатися до хотспоту. Замість нього — ESP32.
- **Bluetooth PAN (`bt-phone`, `esp-bt`): план провалився.** Жодного публічного підтвердження, що інтернет через
  Bluetooth PAN працює на NBT / NBT EVO, немає: відомі успіхи (форуми, 2013-2017) — це авто з CIC, де дані телефона
  йшли через Combox для BMW Live і браузера. `PAN_PROFILE` у кодуванні NBT Evo є, але не переживає перезапуск, і
  ніщо не показує, що сам блок маршрутизує через нього IP. Що знайдено в авто (ID6, `sysetshellevo`):
  - `getc PAN_PROFILE` друкує блок (`NAME: TELEFON_TELEMATIK_ONLINE`, `FUNC: PAN_PROFILE`, `VALUE: NICHT_AKTIV`);
    запис — `setc TELEFON_TELEMATIK_ONLINE.PAN_PROFILE=AKTIV` + `store`; `caflist` показує `...AKTIV=0x01`.
  - Значення читається назад як записане, але жорсткий перезапуск блока повертає `NICHT_AKTIV`.
  - Bluetooth-стек (`/opt/conn/bin/scp`) читає кодування лише при старті; перезапуск лише його ламає сполучення,
    доки не перезапуститься весь блок.
  - Не пробували, лише якщо з'явиться підтвердження: сон шини після `store` або кодування власником (E-Sys /
    BimmerCode) і перевірка, чи з'являється `pan0`. Bluetooth-шляхи лишаються на екрані Setup і в коді, але на авто не працюють.
- **USB Wi-Fi свисток:** у прошивці немає драйвера USB Wi-Fi (лише `devn-asix`, `devn-smsc9500`, `devnp-ecm`,
  `devnp-usbdnet` і вбудовані Ethernet), тож звичайний свисток не запрацює. Запрацює кишеньковий роутер, що
  видно як USB Ethernet (ECM / RNDIS).
- **USB 4G/5G модем:** можливо, якщо модем показується як **CDC-ECM** (драйвер `devnp-ecm`, той самий, що в
  `esp-usb` для ECM-плат) або RNDIS (`devnp-usbdnet`, не перевірено). Багато модемів перемикаються в ECM
  (часто AT-командою, напр. `AT+QCFG="usbnet",1` у Quectel). `pppd` на блоці немає, тож модеми лише з PPP/serial
  не підійдуть. Ще не пробували.

## На справжньому авто (ще перевірити)

- DNS: `opt/conn/etc/resolv.conf` вказує на внутрішній BMW `10.74.83.22`, тому є власні UDP-запити.
- GPS: експортованого джерела позиції ще не знайдено; місце з IP, доки не відомий `gps_file=`.
- TLS: у прошивці є OpenSSL 1.0.1l і libcurl 7.44; HTTPS можна додати пізніше (сховище CA невідоме).
