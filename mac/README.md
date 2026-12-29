# Trial on a Mac

Checks whether a Mac can use the MIDISPORT 8x8/s without a driver: this program talks to it over USB itself. It is a trial, not yet the patchbay editor for the Mac, and it does not give other programs MIDI ports.

**It does not work yet.** With a real device (revision 0110, macOS 26.7.3, Apple silicon) the Mac found it and took the firmware, but the device did not come back afterwards. The cause is not known.

One suspect: after its firmware starts, the device waits only a few seconds for the computer, then disconnects and tries again. A Mac that first asks whether an accessory may connect could never catch up. So the trial now lets it keep waiting, with three changed bytes in the memory of the device; switching it off undoes that. If it still stays away, the trial shows what macOS wrote about USB and keeps it in `midisport-trial/usb-log.txt`.

1. Connect the MIDISPORT to the Mac with USB, set Mode to USB, and switch it off and on.
2. Run `mac/trial.sh`. It loads the firmware, reads the settings and the eight programs, and shows for 20 seconds what comes in.
3. Optional, with a MIDI cable from OUT 1 to IN 1: `mac/trial.sh --loop` sends 200 notes and times them.

It needs Python 3.9 or newer, which comes with Apple's command line tools, and internet the first time. It asks for no password and changes no setting of the Mac. The firmware goes into the memory of the device, which forgets it when switched off; the programs in the device are only read.

Everything it downloads is in the folder `midisport-trial` in your home folder. Remove it with `mac/trial.sh --remove`.

## Why not the open source driver

[midisport-macos](https://github.com/leighsmith/midisport-macos) lists the 8x8/s, but going by its code (November 2026) it does not fit revisions 0110 and 0121. Those show USB product 1031 while they wait for firmware and 1033 when it is loaded. The driver takes 1031 as ready, has no firmware for the 8x8/s and does not know 1033. We did not try it.
