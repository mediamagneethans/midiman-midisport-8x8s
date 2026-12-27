#!/bin/bash
# Tests an output and an input of the MIDISPORT with a normal MIDI cable between them:
#   ./looptest.sh 1 1     (cable from OUT 1 to IN 1)
# First disconnect everything that makes sound: 100 short notes go through.
OUT=${1:-1}; IN=${2:-$OUT}
case "$OUT$IN" in [1-8][1-8]) ;; *) echo "Usage: ./looptest.sh OUT IN, with 1 to 8"; exit 1 ;; esac
HW=$(amidi -l | awk 'tolower($0) ~ /midisport/ {print $2; exit}')
[ -n "$HW" ] || { echo "No MIDISPORT found. Run ./check.sh first"; exit 1; }
BASE=${HW%,*}
RESULT=$(mktemp); trap 'rm -f "$RESULT"' EXIT
amidi -p "$BASE,$((IN - 1))" -d -t 2 > "$RESULT" &
sleep 0.5
NOTES=
for i in $(seq 100); do NOTES+=$(printf '90 %02X 40 90 %02X 00 ' "$i" "$i"); done
amidi -p "$BASE,$((UIT - 1))" -S "$NOTES" || { echo "NOT OK: sending failed"; exit 1; }
wait
# Counts the notes in order. Clock and other realtime messages (F8 to FF) do not count, and
# a status byte that is left out (running status) is not an error.
GOOD=$(tr -s ' \n' '\n\n' < "$RESULT" | awk '
  function hex(h) { return (index("0123456789ABCDEF", substr(h,1,1)) - 1) * 16 + index("0123456789ABCDEF", substr(h,2,1)) - 1 }
  !/^[0-9A-F][0-9A-F]$/ { next }
  { b = hex($0) }
  b >= 248 { next }
  b >= 128 { status = b; n = 0; next }
  status != 144 { next }
  n == 0 { note = b; n = 1; next }
  { n = 0; if (note == int(good / 2) + 1 && b == (good % 2 ? 0 : 64)) good++ }
  END { print good + 0 }')
if [ "$GOOD" = 200 ]; then echo "OK: OUT $OUT to IN $IN, 200 of 200 messages in the right order"
else echo "NOT OK: OUT $OUT to IN $IN, $GOOD of 200 messages in the right order"; exit 1; fi
