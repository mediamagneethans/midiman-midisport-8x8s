# MIDISPORT 8x8/s

Keeps the old Midiman/M-Audio MIDISPORT 8x8/s useful, now that its software no longer runs on current computers:

- **A patchbay editor in your browser.** Reads the eight programs that the device uses without a computer, lets you change them by clicking, writes them and checks the result.
- **An installer for Debian and Raspberry Pi OS.** Loads the firmware when you plug the device in, so that Linux sees 8 MIDI inputs and 8 MIDI outputs.

![The patchbay editor](docs/patchbay.png)

## What has been tested

On a Raspberry Pi 4 with Debian 13 and one real MIDISPORT 8x8/s: loading the firmware, all port names, and reading and writing programs, which stay in the device without power. That reading and writing was done with the program this editor was taken from. **This stand-alone version itself has so far only been tested with a simulated device.** macOS and Windows are untested.

Use it at your own risk. Writing replaces what was in that program, so download your programs first.

## Install

1. Give the MIDISPORT its own power supply and set the MODE button to **USB**. Do not connect it to the computer yet.
2. Get this folder and install:
   ```
   git clone https://github.com/mediamagneethans/midiman-midisport-8x8s
   cd midiman-midisport-8x8s
   ./install.sh
   ```
3. Connect the USB cable, wait 5 seconds and check:
   ```
   ./check.sh
   ```
4. To test a port, connect a MIDI cable from OUT 1 to IN 1, with nothing else attached:
   ```
   ./looptest.sh 1 1
   ```

`./uninstall.sh` removes it again.

## Patchbay editor

```
python3 patchbay.py
```

Open http://localhost:8808 on the same computer.

1. **Read device** asks for the eight programs. Changes on the page that you did not write are forgotten.
2. **Download** saves all eight programs and the port names in a file, to keep or to share.
3. Choose a program and click the connections. Rows are inputs, columns are outputs.
4. **Write to device** writes only that program, then reads it back.

**Load file** puts a downloaded file back into the grid. Nothing goes to the device until you write, one program at a time.

The lamps show signal while the page is open:

- **In** lights when something comes in, not counting clock and active sensing.
- **Out** lights when any program on this computer sends something to that output, clock included. Linux counts this itself; on other systems these lamps are not shown.

Without a computer attached, the device does its own routing and nothing can be shown.

The programs work when the MIDISPORT is used without a computer. With a computer attached, that computer decides what goes where.

| Option | Purpose |
|---|---|
| `--listen 0.0.0.0` | Open the page from another computer, for example with the editor on a Raspberry Pi. **There is no password:** everyone on your network can then write to the device |
| `--port 8808` | Another port for the page |
| `--ports` | Show the names of the MIDI inputs and stop |
| `--control NAME` | Part of the name of the control port, if it is not found by itself |
| `--file PATH` | Where the programs and names are kept, normally `~/.config/midisport-8x8s/patchbay.json` |

## How it works

The device forgets its firmware without power. It first reports itself as USB `0763:1031`; `42-midisport-firmware.rules` then loads the firmware, and it comes back as `0763:1033` with 8 MIDI ports and a control port. The rule in the Debian package does not work with current kernels, which is why this one replaces it.

A program is a SysEx message on the control port:

```
F0 00 01 05 7F 00 00 04 00 41 nn F7                    asks for program nn (1-8)
F0 00 01 05 7F 00 00 04 00 01 nn  a1 b1 ... a8 b8 F7   the answer; sending it writes the program
```

For each input, `a` has a bit for outputs 1-4 and `b` for outputs 5-8, lowest bit first.

Tests, without a device: `python3 -m unittest`

## Thanks and licence

The message format comes from the [ALSA wiki](https://alsa.opensrc.org/USBMidiDevices) and from Bharat Rajagopalan's [midisport-patchbay-editor](https://github.com/bharatrajagopalan/midisport-patchbay-editor).

The code here has the [MIT licence](LICENSE). Two things do not:

- **The logos** in `logo/`, and where they show in the screenshot, are trademarks of their owner. They are only there to show which device this is for, see [logo/NOTICE.md](logo/NOTICE.md).
- **The firmware** belongs to Midiman and is deliberately not in this repository. The installer gets it from the Debian package `midisport-firmware`.

This is not an official product, and not affiliated with or endorsed by Midiman or M-Audio. MIDISPORT, Midiman and M-Audio are names of their owners.
