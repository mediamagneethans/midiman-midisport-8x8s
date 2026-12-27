#!/bin/bash
# Tells how far the MIDISPORT 8x8/s has come. Changes nothing.
SYS=${SYS:-/sys/bus/usb/devices}
FOUND=
for d in "$SYS"/*; do
  [ "$(cat "$d/idVendor" 2>/dev/null)" = 0763 ] || continue
  FOUND=yes
  ID=$(cat "$d/idProduct"); REV=$(cat "$d/bcdDevice")
  echo "M-Audio device: 0763:$ID, revision $REV"
  case "$ID:$REV" in
    1033:*) echo "OK: the firmware is loaded" ;;
    1031:010[0-9]) echo "OK: this old revision needs no firmware" ;;
    1031:0110|1031:0121)
      echo "NOT OK: the device is still waiting for its firmware. The last messages:"
      journalctl -b -u systemd-udevd --no-pager 2>/dev/null | grep -i fxload | tail -5 ;;
    1031:*) echo "NOT OK: no firmware is known for revision $REV" ;;
    *) echo "This is not a MIDISPORT 8x8" ;;
  esac
done
[ -n "$FOUND" ] || { echo "NOT OK: no M-Audio device on USB. Is it switched on, with a USB cable that also carries data?"; exit 1; }

PORTS=$(amidi -l | grep -i 'midisport')
echo "MIDI ports:"
echo "${PORTS:-  none}"
COUNT=$(printf '%s' "$PORTS" | grep -c .)
[ "$COUNT" -eq 9 ] && echo "OK: 8 MIDI ports and 1 control port" || { echo "NOT OK: 9 ports expected, $COUNT found"; exit 1; }
