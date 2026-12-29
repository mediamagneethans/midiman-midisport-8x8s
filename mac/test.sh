#!/bin/bash
# Tests writing and sending on a Mac with the real device, after mac/install.sh. Quits the app first.
#   mac/test.sh write     Writes program 8, first unchanged and then changed, and puts it back
#   mac/test.sh midi      Sends clock and notes. Cables from OUT 1 to IN 1 and from OUT 2 to IN 2, nothing else connected
PROGRAM="$HOME/Applications/MIDISPORT 8x8s.app/Contents/MacOS/MIDISPORT 8x8s"
[ -e "$PROGRAM" ] || { echo "STOPPED: first run mac/install.sh"; exit 1; }
case "${1:-}" in write | midi) ;; *) sed -n 3,4p "$0"; exit 1 ;; esac
pkill -f "$PROGRAM" && sleep 5
"$PROGRAM" --test "$1"
