#!/bin/bash
# Removes the rule and the firmware package. fxload, alsa-utils and python3-rtmidi stay.
sudo rm -f /etc/udev/rules.d/42-midisport-firmware.rules &&
sudo apt-get remove -y midisport-firmware &&
sudo udevadm control --reload && echo "REMOVED"
