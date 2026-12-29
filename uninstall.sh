#!/bin/bash
# Removes the editor from the start of this computer, the rule and the firmware package. fxload, alsa-utils and python3-rtmidi stay.
"$(dirname "$0")/autostart.sh" --remove
sudo rm -f /etc/udev/rules.d/42-midisport-firmware.rules &&
sudo apt-get remove -y midisport-firmware &&
sudo udevadm control --reload && echo "REMOVED"
