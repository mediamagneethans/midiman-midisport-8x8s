# On a Mac

The patchbay editor as an app with a window of its own. No browser, no driver, and Python is inside: it talks to the MIDISPORT 8x8/s over USB itself. The device runs firmware of its own as soon as it is on, so nothing is loaded into it.

**A first version.** With a real device (revision 0110, macOS 26.7.3, Apple silicon) this was tried: reading the settings and the eight programs, writing a program and putting it back, receiving, sending, and USB routing with its filters. In that test all 1202 messages arrived in order, 4.0 ms later as a rule, 9.9 ms in 99 of 100 and 14.9 ms at most. After that the way it talks over USB was changed to be faster; that is not measured with a real device yet.

## Install

There is no download yet. The app is built on your own Mac, which takes a minute or two and needs Python 3.9 to 3.14 (Apple's command line tools have one: `xcode-select --install`) and internet:

```
git clone https://github.com/mediamagneethans/midiman-midisport-8x8s
cd midiman-midisport-8x8s
mac/install.sh
```

Then connect the MIDISPORT with USB, switch it on, set Mode to USB, and open **MIDISPORT 8x8s** in the folder Applications of your home folder, or with Spotlight.

It asks for no password and changes no setting of the Mac. Run `mac/install.sh` again to update; `mac/install.sh --remove` removes everything except your names and connections in `~/.config/midisport-8x8s`.

Closing the window ends the app, unless **USB routing** is on: then it goes on without a window, and a click on it in the Dock brings the window back. Quit (⌘Q) always stops it, and ends the notes that are on. While it is on, the Mac does not go to sleep by itself.

## Test writing and sending

- `mac/test.sh write` keeps a copy of all eight programs, writes program 8 unchanged, then with one cable different, and puts it back. After each step it reads all eight again.
- `mac/test.sh midi` sends clock and notes and measures USB routing. Take everything off the MIDISPORT and connect two MIDI cables: OUT 1 to IN 1, and OUT 2 to IN 2.

Both quit the app first. Open it again afterwards.

## Building it for others

GitHub builds the app for Apple silicon and Intel with every change on `main` (`.github/workflows/mac.yml`), and opens it there without a device. `mac/build.sh FOLDER` does the same on your own Mac.

### Opening a downloaded app for the first time

This is a free hobby project without a paid Apple developer account, so Apple has not checked the app. If you download it instead of building it yourself, macOS says that it could not verify it. That is true: only go on if you trust this project. You can also read the source and build the app yourself, as above; then there is no warning.

1. Open the app once and choose **Done**, not Move to Trash.
2. Go to System Settings, **Privacy & Security**, scroll down to Security and choose **Open Anyway** next to MIDISPORT 8x8s.
3. Confirm with your password. This is needed once per download, and only for this app. Leave the other security settings of your Mac as they are.

## What it does not do

Other programs, such as Ableton Live, do not see the MIDISPORT: this editor gives them no MIDI ports, and only one program can use the device at a time.

## Why without a driver and without newer firmware

On Linux the device gets newer firmware and connects again as USB product 1033. On the Mac where we tried this, it connected again but then gave no answer; we do not know why. The firmware that it has of its own did answer.

There is an open source driver, [midisport-macos](https://github.com/leighsmith/midisport-macos), that lists the 8x8/s and would give all programs MIDI ports. It expects product 1031, which is what the device shows without newer firmware, so it may work. We did not try it: people report that it hangs or crashes some music programs on recent versions of macOS.
