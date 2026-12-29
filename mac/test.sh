#!/bin/bash
# Tests writing and sending on a Mac with the real device, after mac/install.sh. Stops the editor first.
#   mac/test.sh write     Writes program 8, first unchanged and then changed, and puts it back
#   mac/test.sh midi      Sends clock and notes. Cables from OUT 1 to IN 1 and from OUT 2 to IN 2, nothing else connected
PLACE="$HOME/Library/Application Support/midisport-8x8s"
[ -e "$PLACE/.midisport-app" ] || { echo "STOPPED: first run mac/install.sh"; exit 1; }
case "${1:-}" in write) TEST=writetest.py ;; midi) TEST=livetest.py ;; *) sed -n 3,4p "$0"; exit 1 ;; esac
pkill -f "$PLACE/patchbay.py" && sleep 4
PYTHONDONTWRITEBYTECODE=1 "$PLACE/python/bin/python3" "$PLACE/$TEST"
