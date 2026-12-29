#!/bin/bash
# Lets the patchbay editor start by itself with this computer, and puts it in the menu of the desktop.
# Options go to patchbay.py, for example: ./autostart.sh --listen 0.0.0.0
# Undo: ./autostart.sh --remove
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
NAME=midisport-patchbay
UNIT=/etc/systemd/system/$NAME.service
MENU=${XDG_DATA_HOME:-$HOME/.local/share}/applications/$NAME.desktop
PYTHON=$(command -v "${PYTHON:-python3}")
stop() { echo "STOPPED: $1"; exit 1; }

[ "$(id -u)" != 0 ] || stop "run this as yourself, not with sudo; it asks for your password when needed"
command -v systemctl >/dev/null || stop "this computer does not use systemd"

if [ "${1:-}" = --remove ]; then
  if [ -e "$UNIT" ]; then
    sudo systemctl disable --now "$NAME" && sudo rm -f "$UNIT" && sudo systemctl daemon-reload || stop "the service could not be removed"
  fi
  rm -f "$MENU"
  echo "REMOVED: the editor no longer starts by itself"
  exit
fi

"$PYTHON" -c 'import rtmidi' 2>/dev/null || stop "python-rtmidi is missing: sudo apt install python3-rtmidi"

PORT=8808 LAST='' OPTIONS=''
quoted() { printf '"%s"' "$(printf %s "$1" | sed 's/[\\"]/\\&/g; s/%/%%/g; s/\$/$$/g')"; }
for option in "$@"; do
  [ "$LAST" != --port ] || PORT=$option
  case $option in --port=*) PORT=${option#*=} ;; esac
  OPTIONS="$OPTIONS $(quoted "$option")"
  LAST=$option
done

answers() { "$PYTHON" -c "import socket; socket.create_connection(('127.0.0.1', $PORT), 1)" 2>/dev/null; }
[ ! -e "$UNIT" ] || sudo systemctl stop "$NAME"
! answers || stop "port $PORT is in use. If you started the editor by hand, stop it with Ctrl+C and run this again"

# It listens on this computer only, unless you say otherwise, and opens MIDI only while the page is open or USB routing is on.
sudo tee "$UNIT" >/dev/null <<END || stop "the service could not be installed"
[Unit]
Description=Patchbay editor for the MIDISPORT 8x8/s
After=network.target sound.target

[Service]
User=$(id -un)
SupplementaryGroups=audio
Environment=PYTHONUNBUFFERED=1
ExecStart=$(quoted "$PYTHON") $(quoted "$HERE/patchbay.py")$OPTIONS
Restart=on-failure
RestartSec=5
KillSignal=SIGINT
TimeoutStopSec=20
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
END
sudo systemctl daemon-reload && sudo systemctl enable "$NAME" && sudo systemctl restart "$NAME" || stop "the service did not start: systemctl status $NAME"

mkdir -p "$(dirname "$MENU")" && cat > "$MENU" <<END
[Desktop Entry]
Type=Application
Name=MIDISPORT 8x8/s patchbay
Comment=Edit the programs of the MIDISPORT 8x8/s
Exec=xdg-open http://localhost:$PORT/
Icon=audio-card
Categories=AudioVideo;Audio;
END

for _ in 1 2 3 4 5 6 7 8 9 10; do
  if answers; then
    echo "DONE. Open http://localhost:$PORT/ or choose MIDISPORT 8x8/s patchbay in the menu"
    exit
  fi
  sleep 1
done
stop "the editor does not answer: journalctl -u $NAME"
