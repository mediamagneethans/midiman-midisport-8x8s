#!/bin/bash
# Puts the patchbay editor on this Mac as an app. No driver, no password, no setting of the Mac is changed.
# Run it again to update. Undo: mac/install.sh --remove
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
PLACE="$HOME/Library/Application Support/midisport-8x8s"
APP="$HOME/Applications/MIDISPORT 8x8s.app"
TRIAL=$HOME/midisport-trial
stop() { echo "STOPPED: $1"; exit 1; }

[ "$(uname)" = Darwin ] || stop "this is for a Mac. On Linux: ./install.sh"
[ "$(id -u)" != 0 ] || stop "run this without sudo"

# A running editor holds the device. It ends its notes before it stops.
halt() {
  pkill -f "$PLACE/patchbay.py" || return 0
  for _ in $(seq 24); do pgrep -f "$PLACE/patchbay.py" >/dev/null || return 0; sleep .25; done
  stop "the editor does not stop. Restart the Mac and try again"
}

# Only folders that this program made itself.
ours() { [ ! -e "$1" ] || [ -e "$1/.midisport-$2" ] || stop "$1 was not made by this program"; }
ours "$PLACE" app; ours "$TRIAL" trial
[ ! -e "$APP" ] || [ -e "$PLACE" ] || stop "$APP was not made by this program"

if [ "${1:-}" = --remove ]; then
  halt
  rm -rf "$PLACE" "$APP" "$TRIAL"
  echo "REMOVED. Your names and connections are still in ~/.config/midisport-8x8s"
  exit
fi

echo "macOS $(sw_vers -productVersion), $(uname -m)"
xcode-select -p >/dev/null 2>&1 || command -v python3 | grep -qv '^/usr/bin/' || stop "Python is missing. Run: xcode-select --install"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || stop "Python 3.9 or newer is needed"
halt
mkdir -p "$PLACE" "$HOME/Applications" && touch "$PLACE/.midisport-app" || stop "could not make $PLACE"
rm -rf "$PLACE/logo"
cp -R "$HERE/patchbay.py" "$HERE/usbmidi.py" "$HERE/patchbay.html" "$HERE/livetest.py" "$HERE/logo" \
  "$HERE/mac/writetest.py" "$HERE/mac/start.sh" "$PLACE/" || stop "the program could not be copied"
"$PLACE/python/bin/python3" -c '' 2>/dev/null || { rm -rf "$PLACE/python"; python3 -m venv "$PLACE/python"; } || stop "Python could not make its own folder"
"$PLACE/python/bin/python3" -m pip install -q --no-cache-dir --disable-pip-version-check --only-binary :all: --require-hashes -r "$HERE/mac/requirements.txt" ||
  stop "the USB library could not be installed"
rm -rf "$APP"
osacompile -o "$APP" -e "do shell script quoted form of \"$PLACE/start.sh\"" || stop "the app could not be made"
rm -rf "$TRIAL"   # Of the trial that came before this.
echo "DONE. Open MIDISPORT 8x8s in the folder Applications of your home folder, or with Spotlight"
