#!/usr/bin/env bash
# Build NetLink: the QNX daemon (netlink-qnx), the HMI screen plugin (libNetLink.so -> NetLink), stage the plugin
# folder for the installer (Deck) / install-to-car.sh. Host builds for tests: build/netlink-host, build/core_host.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
HOSTCC=(cc -std=c11 -D_DEFAULT_SOURCE -D_DARWIN_C_SOURCE -Wall -Wextra -Werror -I vendor/nbte/c -I src)
daemon=(src/netlink.c src/nl_core.c src/nl_sys.c src/nl_setup.c src/nl_setup_run.c src/nl_wpa.c src/nl_slip.c
        src/nl_usb.c src/nl_ipheth.c src/nl_frames.c src/nl_stick.c)
"${HOSTCC[@]}" "${daemon[@]}" -o build/netlink-host
"${HOSTCC[@]}" tests/core_host.c src/nl_core.c -o build/core_host
"${HOSTCC[@]}" tests/setup_host.c src/nl_setup.c -o build/setup_host
"${HOSTCC[@]}" tests/frames_host.c src/nl_frames.c -o build/frames_host
build/frames_host
echo "built build/netlink-host, build/core_host, build/setup_host (host test builds)"
[[ ${1:-} == --host-only ]] && exit 0
source vendor/nbte/c/qnx-build.sh
qnx_exe build/netlink-qnx "${daemon[@]}"
qnx_plugin build/NetLink libNetLink.so src/netlink_app.cpp src/nl_setup.c
OUT=${1:-../../packages/NetLink}
mkdir -p "$OUT"
python3 res/make_images.py build
cp build/NetLink build/netlink-qnx build/NetLink_ALL_Images.zip res/NetLink.xml res/NetLink.manifest res/nbtapp.ini "$OUT/"
sed -n 's/^#define NL_APP_VERSION "\(.*\)"/\1/p' src/nl_version.h > "$OUT/version.txt"
chmod 755 "$OUT/NetLink" "$OUT/netlink-qnx"
# The USB Wi-Fi stick: only with its firmware (STICK_FIRMWARE=FILE, wifi/README.md); without it the menu hides it
if [[ -n ${STICK_FIRMWARE:-} ]]; then
    bash wifi/build.sh unit
    cp build/wifistick-qnx "$OUT/"
    cp "$STICK_FIRMWARE" "$OUT/rtw8822b_fw.bin"
    chmod 755 "$OUT/wifistick-qnx"
fi
echo "staged in $OUT"
