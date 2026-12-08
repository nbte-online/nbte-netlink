#!/bin/sh
# emu-coding.sh - stand-in for /opt/sys/bin/sysetshellevo in the emulator (the real one hangs there without the
# coding backend). Same stdin protocol as far as NetLink Setup uses it: getc, setc NAME=VALUE, store, dumpc,
# caflist, exit. Values live in RAM: /dev/shmem/emu-coding/<NAME> (PAN_PROFILE starts "off").
# Use: coding_shell=<plugin dir>/emu-coding.sh in netlink.conf. Emulator only, never copied to a car.
D=/dev/shmem/emu-coding
mkdir -p $D
[ -f $D/PAN_PROFILE ] || echo va_PAN_PROFILE_nicht_aktiv > $D/PAN_PROFILE
while read -r cmd arg; do
  echo "syset:> $cmd $arg"
  case "$cmd" in
    getc) if [ -f "$D/$arg" ]; then echo "$arg = $(cat $D/$arg)"; else echo "ERROR unknown parameter $arg"; fi ;;
    setc) echo "${arg#*=}" > "$D/${arg%%=*}.pending" ;;
    store) for p in $D/*.pending; do [ -f "$p" ] && cat "$p" > "${p%.pending}" && rm "$p"; done ;;   # no rename() on /dev/shmem
    dumpc) for v in $D/*; do [ -f "$v" ] && echo "TELEFON_TELEMATIK_ONLINE.${v##*/} = $(cat $v)"; done
           echo "TELEFON_TELEMATIK_ONLINE.DUN_PROFILE = va_DUN_PROFILE_aktiv"
           echo "HMI.HMI_BRAND = va_HMI_BRAND_bmw" ;;
    caflist) echo "TELEFON_TELEMATIK_ONLINE.PAN_PROFILE"
             echo "  va_PAN_PROFILE_nicht_aktiv (0x00)"
             echo "  va_PAN_PROFILE (0x01)" ;;
    exit) exit 0 ;;
  esac
done
