#!/bin/bash
# Builds the app on this Mac and puts it in the folder Applications of your home folder.
# No driver, no password, no setting of the Mac is changed. Run it again to update. Undo: mac/install.sh --remove
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
APP="$HOME/Applications/MIDISPORT 8x8s.app"
PROGRAM="$APP/Contents/MacOS/MIDISPORT 8x8s"
OLD="$HOME/Library/Application Support/midisport-8x8s"   # The first version, which used the browser.
stop() { echo "STOPPED: $1"; exit 1; }

[ "$(uname)" = Darwin ] || stop "this is for a Mac. On Linux: ./install.sh"
[ "$(id -u)" != 0 ] || stop "run this without sudo"

# A running editor holds the device. It ends its notes before it stops.
halt() {
  for running in "$PROGRAM" "$OLD/patchbay.py"; do
    pkill -f "$running" || continue
    for _ in $(seq 32); do pgrep -f "$running" >/dev/null || continue 2; sleep .25; done
    stop "the running editor does not stop. Quit it and try again"
  done
}
[ ! -e "$OLD" ] || [ -e "$OLD/.midisport-app" ] || stop "$OLD was not made by this program"
[ ! -e "$APP" ] || [ -e "$PROGRAM" ] || [ -e "$OLD" ] || stop "$APP was not made by this program"

if [ "${1:-}" = --remove ]; then
  halt
  rm -rf "$APP" "$OLD"
  echo "REMOVED. Your names and connections are still in ~/.config/midisport-8x8s"
  exit
fi

echo "macOS $(sw_vers -productVersion), $(uname -m)"
xcode-select -p >/dev/null 2>&1 || command -v python3 | grep -qv '^/usr/bin/' || stop "Python is missing. Run: xcode-select --install"
python3 -c 'import sys; sys.exit(not (3, 9) <= sys.version_info < (3, 15))' || stop "Python 3.9 to 3.14 is needed"
BUILD=$(mktemp -d) || stop "no room for building"
trap 'rm -rf "$BUILD"' EXIT
echo "Building the app. This takes a minute or two."
"$HERE/mac/build.sh" "$BUILD" || stop "the app could not be built. Nothing was changed"
halt
mkdir -p "$HOME/Applications" && rm -rf "$APP" "$OLD" && mv "$BUILD/MIDISPORT 8x8s.app" "$APP" || stop "the app could not be put in place"
echo "DONE. Open MIDISPORT 8x8s in the folder Applications of your home folder, or with Spotlight"
