# MIDISPORT 8x8/s

MIDISPORT 8x8/s is a 19-inch rack USB to MIDI-interface (8 DIN in / 8 DIN out, 128×128 Channels) with build-in SMPTE/MTC-sync. It was manufactured by Midiman, the predecessor of M-Audio, in the early 2000s.

This interface keeps the hardware patchbay useful, now that its software no longer runs on current computers:

- **A patchbay editor in your browser.** Reads the eight programs that the device uses without a computer, lets you change them by clicking, writes them and checks the result.
- **USB routing with filters.** The computer passes MIDI on itself, with a filter for MIDI channels, clock, start/stop and program changes at each output. The device cannot do that alone.
- **An installer for Debian and Raspberry Pi OS.** Loads the firmware when you plug the device in, so that Linux sees 8 MIDI inputs and 8 MIDI outputs.

![The patchbay editor](docs/patchbay.png)

## Where it works

You need a MIDISPORT 8x8/s and a computer with Linux, or a Mac. Nothing else: no other software, no account, and no internet after installing.

| System | |
|---|---|
| Debian 13 on a Raspberry Pi 4 | Used with a real device. Starting by itself (`autostart.sh`) is not tried there yet |
| Ubuntu 22.04 and 24.04 | Installing, starting with the computer, the page and removing tested; not with a real device |
| Raspberry Pi OS and other Linux with systemd and apt | Should work, not tested |
| macOS | First version, as an app and without a driver: [mac/README.md](mac/README.md). Reading and writing programs and receiving MIDI worked with a real device (revision 0110, macOS 26.7.3, Apple silicon); all 1202 messages of the test of USB routing arrived, about 4 ms later as a rule with the first version |
| Windows | No. We know of no driver for current versions |

On a Windows computer you can still use it: connect the MIDISPORT to a Raspberry Pi and [open the page from your own computer](#patchbay-editor).

Tested with the real device: loading the firmware, all port names, reading and writing programs, the check afterwards, the lamps, and following Mode, Format and the program chosen with Reset. Programs stay in the device without power. Of USB routing: passing on from one input to one output, and both filters. USB routing from the page, or with more cables at once, is only tested with simulated MIDI.

Use it at your own risk. Writing replaces what was in that program, so download your configuration first.

## Install

1. Give the MIDISPORT its own power supply and set the MODE button to **USB**. Do not connect it to the computer yet.
2. Get this folder and install (without `git`: first `sudo apt install git`):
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

To update later:

```
cd midiman-midisport-8x8s
git pull
./autostart.sh
```

If you gave `autostart.sh` options, give them again. `./uninstall.sh` removes everything, except your names and connections in `~/.config/midisport-8x8s`.

## Patchbay editor

After installing, the editor starts by itself with the computer. Choose **MIDISPORT 8x8/s patchbay** in the menu of the desktop, or open http://localhost:8808. It leaves MIDI alone until you open the page or start USB routing.

On a Raspberry Pi without a screen, let it be opened from the other computers on your network, at `http://` + the name of the Pi + `.local:8808`. **There is no password:** everyone on your network can then write to the device.

```
./autostart.sh --listen 0.0.0.0
```

Run `./autostart.sh` again after moving the folder or to change the options, `./autostart.sh --remove` to stop starting by itself. Without autostart: `python3 patchbay.py`.

The page reads the eight programs from the device by itself: when it opens and each time you choose a program. The program that is chosen on the device itself has a green line, and the page follows when you choose another one there.

1. Choose a program and click an input on the left. Its cables light up. Then click the outputs on the right that it should go to.
2. **Write to device** stays grey until you change something. It writes only that program, then reads it back. A dot marks a program with changes that you did not write yet. Reload the page to forget those changes.
3. **Download configuration** saves all eight programs, the port names and the connections of USB mode in a file, to keep or to share.

**Load configuration** puts a downloaded file back on the page. Nothing goes to the device until you write, one program at a time. The connections of USB mode work at once if USB routing is on.

The lamps show signal while the page is open, and the connectors in the drawing turn yellow with them:

- **In** lights when something comes in, not counting clock and active sensing.
- **Out** lights when any program on this computer sends something to that output, clock included. Linux counts this itself. On a Mac only this editor can send to it, so it counts its own.

Without a computer attached, the device does its own routing and nothing can be shown.

These programs are **Standalone mode**: they work when the MIDISPORT is used without a computer. With a computer attached, that computer decides what goes where. For both, the Mode lamp USB on the device is the right one: it pulses steadily when a computer uses the ports, and blinks when the device works by itself.

### USB mode: filters for channels, clock, start/stop and program changes

![USB mode, with the switches at the outputs](docs/live.png)

The programs in the device pass on everything or nothing. In **USB mode**, this computer passes MIDI from the inputs to the outputs itself, and can leave things out per output.

1. Choose **USB mode**, next to **Standalone mode**, and connect inputs to outputs. These connections are kept on the computer; the programs in the device stay as they are.
2. Switch off **clock** for an output that should not follow the tempo, or only **start/stop** for one that should follow the tempo without starting. Without clock there is no start/stop either. Switch off **prog change** for an instrument that should keep its own sound: program changes then do not go there, bank select (a CC) still does.
3. Click **All channels** at an output to choose which of the 16 MIDI channels go there, for example only channel 10 for a drum machine. SysEx has no channel and always goes through.
4. **Start USB routing**. Changes then work at once. **Stop USB routing** ends it.

USB routing goes on when the page is closed, and is on again when the editor starts, until you turn it off. When you take a cable away or turn it off, notes that are still on are ended. It needs Mode USB and a computer that stays on: without it, the device uses its own program again.

Do not use USB routing next to another program that passes MIDI on to the same outputs: everything would arrive twice. Start the editor with `--no-live` on such a computer.

Give an instrument the same name at its input and its output when it is connected with both: USB routing then stops what such an instrument sends straight back, so that nothing goes round for ever.

On a Raspberry Pi 4, all 1202 messages of the test arrived in order, about 2 ms later as a rule and 3 ms in 99 of 100. Two right after the start were 12 ms late, none after that. To measure it on your computer, connect OUT 1 to IN 1 and OUT 2 to IN 2 with nothing else attached, stop USB routing on the page, and run `python3 livetest.py`.

Options, for `autostart.sh` and `patchbay.py`:

| Option | Purpose |
|---|---|
| `--listen 0.0.0.0` | Open the page from another computer, for example with the editor on a Raspberry Pi. **There is no password:** everyone on your network can then write to the device |
| `--port 8808` | Another port for the page |
| `--no-live` | Leave out USB mode |
| `--clock-elsewhere` | USB routing leaves clock and start/stop to another program on this computer. That program reads the switches of the page at `/live`, and can end all notes with a POST to `/panic` |
| `--ports` | Show the names of the MIDI inputs and stop |
| `--control NAME` | Part of the name of the control port, if it is not found by itself |
| `--file PATH` | Where the programs and names are kept, normally `~/.config/midisport-8x8s/patchbay.json` |

## Connections, switches and lamps

From the [manual of the device](https://cf3.zzounds.com/media/MS8x8_manual-584ce2e0bc457ea7acbb630c953e0e40.pdf), in short. The editor shows a drawing of the front and the back: click a part to see what it does. The drawing follows the manual and was checked against a real device.

**Connections**

| | |
|---|---|
| USB | To the computer. Switch the MIDISPORT on first, then connect or start the computer. |
| PC / Mac Host | The old serial connection. Not needed with USB. |
| SMPTE In / Out | Time code from and to a tape machine or similar, as sound. Not MIDI. |

**Mode: press until the lamp you want is on**

| | |
|---|---|
| USB | Lamp pulses steadily: the computer has the ports. Lamp blinks: no computer, and the device works as a patchbay with the chosen program. |
| PC, Mac | The same, for the old serial connection. Not for USB. |
| Cable Test | Tests a MIDI cable between In 8 and Out 8 on the front. Lamps stay on: good. Lamps flash: bad or not connected. The rest does not work meanwhile. |
| Thru | Every input goes to every output, whatever the program says. The computer does not have the ports meanwhile. |

**MIDI Reset**

| | |
|---|---|
| Short press | Stops hanging notes: sends a reset to all outputs. |
| Hold | After a second or two, all MIDI In lamps light except one. That one is the number of the program in use. Let go to keep it, or keep holding to step through 1 to 8 and let go at the one you want. |

**SMPTE: only for time code**

| | |
|---|---|
| Format | The frame rate of the time code: 24, 25, 29.97, 30D (drop frame) or 30. Does nothing while time code is being read or written. |
| Write | Starts and stops time code at SMPTE Out, also without a computer. Holding it moves the start time up, one hour for each blink. Normally it starts at 01:00:00:00. |
| Writing lamp | Time code is going out. |
| Locked lamp | Valid time code is coming in at SMPTE In. With a computer it goes on to it as MIDI Time Code. |

Without a computer, a program change on channel 16 into In 8 also chooses the program. The device remembers its settings without power. The editor shows the lamps of the ports, of Mode and of Format, and which program is chosen. It shows Writing and Locked as hollow lamps, because it is not known whether the device tells about them.

## How it works

The device forgets its firmware without power. It first reports itself as USB `0763:1031`; `42-midisport-firmware.rules` then loads the firmware, and it comes back as `0763:1033` with 8 MIDI ports and a control port. The rule in the Debian package does not work with current kernels, which is why this one replaces it.

A program is a SysEx message on the control port:

```
F0 00 01 05 7F 00 00 04 00 41 nn F7                    asks for program nn (1-8)
F0 00 01 05 7F 00 00 04 00 01 nn  a1 b1 ... a8 b8 F7   the answer; sending it writes the program
```

For each input, `a` has a bit for outputs 1-4 and `b` for outputs 5-8, lowest bit first.

The settings are another message. The manual does not describe it; this was found out with a real device:

```
F0 00 01 05 7F 00 00 04 00 42 F7                       asks for the settings
F0 00 01 05 7F 00 00 04 00 02 xx xx xx xx ff ... pp F7    the answer, 27 bytes
```

`ff` is the frame rate: 0 = 24, 1 = 25, 2 = 30D, 3 = 30, 4 = 29.97. `pp` is the program chosen with Reset, 1-8. Mode is not in it, but the ports are only there in Mode USB. The editor asks for the settings every two seconds while the page is open, and never writes them.

Tests, without a device: `python3 -m unittest`

## Thanks and licence

The message format comes from the [ALSA wiki](https://alsa.opensrc.org/USBMidiDevices) and from Bharat Rajagopalan's [midisport-patchbay-editor](https://github.com/bharatrajagopalan/midisport-patchbay-editor).

The code here has the [MIT licence](LICENSE). Two things do not:

- **The logos** in `logo/`, and where they show in the screenshot, are trademarks of their owner. They are only there to show which device this is for, see [logo/NOTICE.md](logo/NOTICE.md).
- **The firmware** belongs to Midiman and is deliberately not in this repository. The installer gets it from the Debian package `midisport-firmware`.

This is not an official product, and not affiliated with or endorsed by Midiman or M-Audio. MIDISPORT, Midiman and M-Audio are names of their owners.
