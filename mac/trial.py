#!/usr/bin/env python3
"""A trial for macOS: talks to the MIDISPORT 8x8/s over USB by itself, without a driver.

Loads the firmware (into memory only: switching the device off removes it), reads the settings and
the eight programs, and shows what comes in at the MIDI inputs. Writes nothing that the device keeps.

    trial.py FIRMWARE_FOLDER [--loop]     --loop: with a MIDI cable from OUT 1 to IN 1
"""
import os
import plistlib
import statistics
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from patchbay import HEAD, SETTINGS_REQUEST, decode, decode_settings, request  # noqa: E402

VENDOR, WAITING, READY = 0x0763, 0x1031, 0x1033
FIRMWARE = {0x0110: 'MidiSport8x8-2.10.ihx', 0x0121: 'MidiSport8x8-2.21.ihx'}
CPUCS, INTERNAL_END = 0x7F92, 0x1B40   # EZ-USB: the reset register, and the end of its own memory.
CONTROL = 8                            # The ninth cable, after MIDI 1-8.
LISTEN = 20
RETURN = 60                            # Seconds for the device to come back, also when macOS first asks you something.


class Stop(Exception):
    pass


# The firmware, in the same steps as fxload -s MidiSportLoader.ihx -I MidiSport8x8-....ihx on Linux.

def parse(text):
    """The parts of an Intel hex file: [(address, bytes)]. Refuses anything unexpected."""
    parts = []
    for line in text.splitlines():
        if not line.strip() or line.startswith('#'):   # The files of the 8x8 begin with notes.
            continue
        raw = bytes.fromhex(line[1:].strip()) if line[0] == ':' else b''
        if len(raw) < 5 or len(raw) != raw[0] + 5 or sum(raw) & 255:
            raise Stop('the firmware file is damaged')
        if raw[3] == 1:
            return parts
        address = raw[1] << 8 | raw[2]
        if raw[3] or address + raw[0] > INTERNAL_END:
            raise Stop('the firmware file is not for this device')
        parts.append((address, raw[4:-1]))
    raise Stop('the firmware file is not complete')


def load(device, files):
    def poke(address, data):
        if device.ctrl_transfer(0x40, 0xA0, address, 0, data, 2000) != len(data):
            raise Stop('the device did not take the firmware')

    for number, parts in enumerate(files, 1):
        poke(CPUCS, b'\x01')           # Hold the processor while its memory changes.
        for address, data in parts:
            poke(address, data)
        try:
            poke(CPUCS, b'\x00')
        except Exception as error:     # At the last start the device may leave before it answers.
            if number < len(files):
                raise
            print(f'  at the start of the firmware: {error}')


def on_usb():
    """The M-Audio devices that macOS itself sees: [(product, revision, name)]. Only looks."""
    found = []

    def walk(item):
        if item.get('idVendor') == VENDOR:
            found.append((item.get('idProduct', 0), item.get('bcdDevice', 0), str(item.get('IORegistryEntryName', ''))))
        for child in item.get('IORegistryEntryChildren', []):
            walk(child)

    raw = subprocess.run(['/usr/sbin/ioreg', '-a', '-l', '-p', 'IOUSB'], capture_output=True, timeout=10).stdout
    for top in (lambda tree: tree if isinstance(tree, list) else [tree])(plistlib.loads(raw)) if raw else []:
        walk(top)
    return found


def wait_for_return(look, sleep, now=time.monotonic):
    """Follow what macOS sees until the device is back with its firmware. Prints every change."""
    start, before = now(), None
    print(f'Waiting up to {RETURN} seconds for the device to come back.')
    print('  If macOS asks whether this accessory may connect, that is the MIDISPORT with its new name.', flush=True)
    while now() - start < RETURN:
        seen = look()
        if seen != before:
            text = ', '.join(f'{product:04x} revision {revision:04x} {name}'.strip() for product, revision, name in seen)
            print(f'  after {now() - start:.1f} s macOS sees: {text or "no MIDISPORT"}', flush=True)
            before = seen
        if any(product == READY for product, _, _ in seen):
            return
        sleep(.25)
    raise Stop('the device did not come back with its firmware. Switch it off and on')


# MIDI in packets of four bytes: three of MIDI, then the cable (high half) and how many bytes count.

def pack(cable, message):
    message = bytes(message)
    return b''.join(message[i:i + 3].ljust(3, b'\0') + bytes([cable << 4 | len(message[i:i + 3])])
                    for i in range(0, len(message), 3))


def unpack(raw):
    raw = bytes(raw)
    return [(raw[i + 3] >> 4, raw[i:i + (raw[i + 3] & 3)]) for i in range(0, len(raw) - 3, 4) if raw[i + 3] & 3]


class Midisport:
    def __init__(self, device, timeout):
        self.device, self.timeout = device, timeout
        try:
            settings = device.get_active_configuration()
        except Exception:
            device.set_configuration()
            settings = device.get_active_configuration()
        found = [(e.bEndpointAddress, e.wMaxPacketSize) for e in settings[(0, 0)]]
        print('  USB endpoints:', ' '.join(f'{address:02x}/{size}' for address, size in found))
        if len(found) < 5 or not found[0][0] & 0x80 or found[2][0] & 0x80 or found[4][0] & 0x80:
            raise Stop('the device looks different on USB than expected')
        # By their place in the list, like the Linux driver: 0 is all inputs, 2 the even cables, 4 the odd ones.
        self.inp, self.size, self.outs = found[0][0], found[0][1], (found[2][0], found[4][0])
        self.sysex = bytearray()

    def send(self, cable, message):
        self.device.write(self.outs[cable % 2], pack(cable, message), 1000)

    def read(self, wait):
        try:
            return unpack(self.device.read(self.inp, self.size, max(1, int(wait * 1000))))
        except self.timeout:
            return []

    def ask(self, message, understand, wait=2):
        self.sysex.clear()
        self.send(CONTROL, message)
        until = time.monotonic() + wait
        while time.monotonic() < until:
            for cable, data in self.read(.1):
                for byte in data if cable == CONTROL else b'':
                    if byte >= 0xF8:
                        continue
                    if byte == 0xF0:
                        self.sysex.clear()
                    self.sysex.append(byte)
                    if byte == 0xF7 and (answer := understand(bytes(self.sysex))) is not None:
                        return answer
        return None


def loop(midisport, count=200):
    """Send notes from OUT 1 to IN 1 over a cable, and time them."""
    times = []
    while midisport.read(.05):
        pass
    for i in range(count):
        note = bytes([0x90 if i % 2 == 0 else 0x80, 36 + i // 2 % 60, 1])
        start, got = time.perf_counter(), b''
        midisport.send(0, note)
        while len(got) < 3 and time.perf_counter() - start < .1:
            got += b''.join(data for cable, data in midisport.read(.05) if cable == 0 and data[0] < 0xF8)
        if got == note:
            times.append((time.perf_counter() - start) * 1000)
    print(f'  {len(times)} of {count} messages came back')
    if times:
        print(f'  there and back: {statistics.median(times):.1f} ms typical, {max(times):.1f} ms at most')
    return len(times) == count


def listen(midisport, seconds=LISTEN):
    print(f'\nPlay on an instrument at any MIDI IN. Listening for {seconds} seconds...')
    until, counts = time.monotonic() + seconds, {}
    while time.monotonic() < until:
        for cable, data in midisport.read(.1):
            if cable < CONTROL and data[0] < 0xF8:   # Leave out clock.
                counts[cable] = counts.get(cable, 0) + 1
                if counts[cable] <= 5:
                    print(f'  MIDI IN {cable + 1}: {data.hex(" ")}', flush=True)
    for cable, count in sorted(counts.items()):
        print(f'  MIDI IN {cable + 1}: {count} messages in total')
    if not counts:
        print('  nothing came in')


def run(find, timeout, folder, with_loop=False, sleep=time.sleep, look=on_usb, release=lambda: None, afresh=lambda: None):
    """find(product) gives the USB device or None; release() lets go of it; afresh() starts this program again."""
    device = find(READY)
    if device is None:
        device = find(WAITING)
        if device is None:
            raise Stop('no MIDISPORT 8x8/s found on USB. Is it on, connected to this Mac, and is Mode on USB?')
        revision = device.bcdDevice
        print(f'Found: MIDISPORT 8x8/s, revision {revision:04x}')
        if 0x0100 <= revision <= 0x0109:
            print('  this revision needs no firmware')
        elif revision not in FIRMWARE:
            raise Stop(f'no firmware is known for revision {revision:04x}')
        else:
            files = [parse((Path(folder) / name).read_text()) for name in ('MidiSportLoader.ihx', FIRMWARE[revision])]
            load(device, files)
            release()                  # Do not hold on to the device under its old name.
            wait_for_return(look, sleep)
            print('OK: the firmware is loaded')
            for _ in range(12):
                sleep(.25)
                device = find(READY)
                if device is not None:
                    break
            else:
                afresh()
                raise Stop('macOS sees the device, but this program cannot reach it')
    else:
        print('Found: MIDISPORT 8x8/s, the firmware is already loaded')

    midisport = Midisport(device, timeout)
    settings = midisport.ask([*HEAD, SETTINGS_REQUEST, 0xF7], decode_settings)
    if settings is None:
        raise Stop('the device gives no answer about its settings')
    print(f'OK: the device answers. Format {settings["format"]}, program {settings["program"]}')
    programs = [midisport.ask(request(n), lambda raw, n=n: decode(raw, n)) for n in range(1, 9)]
    print(f'{"OK" if None not in programs else "NOT OK"}: {8 - programs.count(None)} of 8 programs read')
    if with_loop:
        print('Cable from OUT 1 to IN 1:')
        print('OK' if loop(midisport) else 'NOT OK: messages are missing')
    else:
        listen(midisport)


def main():
    import libusb_package
    import usb.core
    import usb.util
    seen = []

    def find(product):
        device = libusb_package.find(idVendor=VENDOR, idProduct=product)
        if device is not None:
            seen.append(device)
        return device

    def release():
        while seen:
            usb.util.dispose_resources(seen.pop())

    def afresh():
        """The USB library may miss a device that comes back while it runs. Once is enough."""
        if '--again' not in sys.argv:
            print('  starting again to reach it', flush=True)
            os.execv(sys.executable, [sys.executable, *sys.argv, '--again'])

    try:
        run(find, usb.core.USBTimeoutError, sys.argv[1], '--loop' in sys.argv[2:], release=release, afresh=afresh)
        print('\nREADY: this Mac can use the MIDISPORT without a driver')
    except Stop as error:
        sys.exit(f'\nSTOPPED: {error}')
    except usb.core.USBError as error:
        sys.exit(f'\nSTOPPED: macOS or the device refused: {error}')
    finally:
        release()


if __name__ == '__main__':
    main()
