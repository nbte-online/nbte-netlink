#!/bin/sh
# emu-coding.sh - stand-in for /opt/sys/bin/sysetshellevo in the emulator (the real one hangs there without the
# coding backend). Same stdin protocol as far as NetLink Setup uses it: getstate, getlast, getc, setc NAME=VALUE,
# store, dumpc, caflist, exit. Values live in RAM: /dev/shmem/emu-coding.<NAME>, both start NICHT_AKTIV.
# `echo ReadOnly > /dev/shmem/emu-coding.state` plays a unit that is still starting: store keeps the change pending.
# Use: coding_shell=<plugin dir>/emu-coding.sh in netlink.conf. Emulator only, never copied to a car.
D=/dev/shmem/emu-coding                    # a prefix, not a folder: /dev/shmem has no folders
G=TELEFON_TELEMATIK_ONLINE
[ -f $D.PAN_PROFILE ] || echo NICHT_AKTIV > $D.PAN_PROFILE
[ -f $D.WLAN_CLIENT ] || echo NICHT_AKTIV > $D.WLAN_CLIENT
[ -f $D.state ] || echo FullyOperable > $D.state
[ -f $D.last ] || echo 0x09 > $D.last
while read -r cmd arg; do
  echo "SysetShell> $cmd $arg"
  name=${arg#$G.}
  case "$cmd" in
    getstate) echo "#STATE: $(cat $D.state)" ;;
    getlast) echo "#LAST STORED CHANGE_ID=$(cat $D.last)" ;;
    getc) if [ -f "$D.$name" ]; then
            echo "  NAME: $G"; echo "  ADDR: 0x0d"; echo "  FUNC: $name"; echo " MODIF: OK"; echo "  SIZE: 0x01"
            echo " VALUE: $(cat $D.$name)"
          else echo "ERROR unknown parameter $arg"; fi ;;
    setc) echo "${name#*=}" > "$D.${name%%=*}"; echo "#SET RESULT: OK" ;;
    store) case "$(cat $D.last)" in        # the numbers are hex; this shell cannot count
             0x09) id=0x0a ;; 0x0a) id=0x0b ;; 0x0b) id=0x0c ;; *) id=0x09 ;;
           esac
           echo "#STORED"
           if [ "$(cat $D.state)" = FullyOperable ]; then
             echo $id > $D.last
             echo "#PENDING CHANGE_ID=$id#LAST STORED CHANGE_ID=$id"
           else echo "#PENDING CHANGE_ID=${id}Store will be executed only in 'FullyOperable' state."; fi ;;
    dumpc) for v in PAN_PROFILE WLAN_CLIENT; do echo "setc $G.$v=$(cat $D.$v)"; done
           echo "setc $G.DUN_PROFILE=AKTIV" ;;
    caflist) name=${name%.*}
             echo "$G.$name.NICHT_AKTIV=0x00"
             echo "$G.$name.AKTIV=0x01" ;;
    exit) exit 0 ;;
  esac
done
