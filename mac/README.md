# On a Mac

The patchbay editor as an app, without a driver: it talks to the MIDISPORT 8x8/s over USB itself. The device runs firmware of its own as soon as it is on, so nothing is loaded into it.

**A first version.** With a real device (revision 0110, macOS 26.7.3, Apple silicon) only this was tried: reading the settings and the eight programs, and receiving MIDI. Writing, sending and Live are tested with a simulated device only. Try them with the tests below first.

## Install

1. Connect the MIDISPORT to the Mac with USB, switch it on and set Mode to USB.
2. Get this folder and run `mac/install.sh`. It needs Python 3.9 or newer, which comes with Apple's command line tools (`xcode-select --install`), and internet.
3. Open **MIDISPORT 8x8s** in the folder Applications of your home folder, or with Spotlight. The page opens in your browser. No Terminal needed from now on.

It asks for no password and changes no setting of the Mac. The program stops by itself about five minutes after you close the page, unless Live is on. Run `mac/install.sh` again to update; `mac/install.sh --remove` removes everything except your names and connections in `~/.config/midisport-8x8s`.

## Test writing and sending

- `mac/test.sh write` keeps a copy of all eight programs, writes program 8 unchanged, then with one cable different, and puts it back. After each step it reads all eight again.
- `mac/test.sh midi` sends clock and notes and measures Live. Take everything off the MIDISPORT and connect two MIDI cables: OUT 1 to IN 1, and OUT 2 to IN 2.

Both stop the editor first. Open the app again afterwards.

## What it does not do

Other programs, such as Ableton Live, do not see the MIDISPORT: this editor gives them no MIDI ports, and only one program can use the device at a time.

## Why without a driver and without newer firmware

On Linux the device gets newer firmware and connects again as USB product 1033. On the Mac where we tried this, it connected again but then gave no answer; we do not know why. The firmware that it has of its own did answer.

There is an open source driver, [midisport-macos](https://github.com/leighsmith/midisport-macos), that lists the 8x8/s and would give all programs MIDI ports. It expects product 1031, which is what the device shows without newer firmware, so it may work. We did not try it: people report that it hangs or crashes some music programs on recent versions of macOS.
