#!/bin/bash
# Installs the firmware for the MIDISPORT 8x8/s on Debian or Raspberry Pi OS, and what patchbay.py needs.
# Undo: ./uninstall.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
RULE=/etc/udev/rules.d/42-midisport-firmware.rules
stop() { echo "STOPPED: $1"; exit 1; }

[ "$(uname -s)" = Linux ] || stop "this is for Linux"
sudo true || stop "no sudo"

echo "=== Packages"
sudo apt-get update || stop "the package list could not be updated"
VERSION=$(LC_ALL=C apt-cache policy midisport-firmware | awk '/Candidate:/ {print $2}')
if [ -z "$VERSION" ] || [ "$VERSION" = "(none)" ]; then
  stop "midisport-firmware not found: 'non-free-firmware' (Debian 11 and older: 'non-free', Ubuntu: 'multiverse') is not in your package sources. Nothing was changed"
fi
sudo apt-get install -y midisport-firmware fxload alsa-utils python3-rtmidi || stop "installing failed"

echo "=== Checking the files"
for f in /usr/sbin/fxload /usr/share/usb/maudio/MidiSportLoader.ihx \
         /usr/share/usb/maudio/MidiSport8x8-2.10.ihx /usr/share/usb/maudio/MidiSport8x8-2.21.ihx; do
  [ -e "$f" ] || stop "$f is missing from the package. The rule was not installed"
  echo "  $f"
done

echo "=== Installing the rule"
if [ -e "$RULE" ] && ! cmp -s "$HERE/42-midisport-firmware.rules" "$RULE"; then
  sudo cp -p "$RULE" "$RULE.bak" && echo "  the previous one is in $RULE.bak"
fi
sudo install -m 644 "$HERE/42-midisport-firmware.rules" "$RULE" || stop "the rule could not be installed"
sudo udevadm control --reload || stop "udev could not load the rule"

echo "=== Starting the patchbay editor with this computer"
"$HERE/autostart.sh" || echo "  The firmware is installed, but the editor does not start by itself. You can start it with: python3 patchbay.py"

echo "DONE. Unplug the USB cable of the MIDISPORT, plug it in again, wait 5 seconds and run: ./check.sh"
