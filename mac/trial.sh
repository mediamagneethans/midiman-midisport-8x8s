#!/bin/bash
# Trial for macOS, without a driver, without a password and without changing any setting of the Mac.
# Everything it needs comes into one folder, ~/midisport-trial. Undo: ./trial.sh --remove
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
PLACE=$HOME/midisport-trial
URL=https://downloads.sourceforge.net/project/usb-midi-fw/midisport-firmware/1.2/midisport-firmware-1.2.tar.gz
SUM=2aa82ef0bf26647fbdda4c2e9ed0033b41bd0f1b4020b87fa073e4462a048b2d
stop() { echo "STOPPED: $1"; exit 1; }

if [ "${1:-}" = --remove ]; then
  [ ! -e "$PLACE" ] || [ -e "$PLACE/.midisport-trial" ] || stop "$PLACE was not made by this trial"
  rm -rf "$PLACE" && echo "REMOVED: $PLACE. Switch the MIDISPORT off and on, and nothing is left"
  exit
fi

[ "$(uname)" = Darwin ] || stop "this trial is for a Mac"
[ "$(id -u)" != 0 ] || stop "run this without sudo"
echo "macOS $(sw_vers -productVersion), $(uname -m)"
xcode-select -p >/dev/null 2>&1 || command -v python3 | grep -qv '^/usr/bin/' || stop "Python is missing"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || stop "Python 3.9 or newer is needed"

[ ! -e "$PLACE" ] || [ -e "$PLACE/.midisport-trial" ] || stop "$PLACE already exists and is not from this trial"
mkdir -p "$PLACE" && touch "$PLACE/.midisport-trial" || stop "could not make $PLACE"
if [ ! -e "$PLACE/firmware/MidiSportLoader.ihx" ]; then
  curl -fsSL -o "$PLACE/firmware.tar.gz" "$URL" || stop "the firmware could not be downloaded"
  echo "$SUM  $PLACE/firmware.tar.gz" | shasum -a 256 -c - >/dev/null || stop "the firmware is not the file that was expected"
  mkdir -p "$PLACE/firmware" && tar -xzf "$PLACE/firmware.tar.gz" -C "$PLACE/firmware" --strip-components 1 || stop "the firmware could not be unpacked"
fi
[ -x "$PLACE/python/bin/python3" ] || python3 -m venv "$PLACE/python" || stop "Python could not make its own folder"
"$PLACE/python/bin/python3" -m pip install -q --no-cache-dir --disable-pip-version-check --only-binary :all: --require-hashes -r "$HERE/requirements.txt" ||
  stop "the USB library could not be installed"
PYTHONDONTWRITEBYTECODE=1 "$PLACE/python/bin/python3" "$HERE/trial.py" "$PLACE/firmware" "$@"
