#!/usr/bin/env python3
"""A trial for macOS: talks to the MIDISPORT 8x8/s over USB by itself, without a driver.

Asks the device for its settings as it is. Only when it gives no answer, starts the newer firmware
(in memory only: switching the device off removes it) and asks again. Then reads the settings and
the eight programs, and shows what comes in at the MIDI inputs. Writes nothing that the device keeps.

    trial.py FIRMWARE_FOLDER [--loop]     --loop: with a MIDI cable from OUT 1 to IN 1
"""
import os
import queue
import re
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from patchbay import HEAD, SETTINGS_REQUEST, decode, decode_settings, request  # noqa: E402

VENDOR, WAITING, READY = 0x0763, 0x1031, 0x1033
FIRMWARE = {0x0110: 'MidiSport8x8-2.10.ihx', 0x0121: 'MidiSport8x8-2.21.ihx'}
CPUCS, INTERNAL_END = 0x7F92, 0x1B40   # EZ-USB: the reset register, and the end of its own memory.
CONTROL = 8                            # The ninth cable, after MIDI 1-8.
LISTEN = 20

# Switched on, the device already runs firmware of its own, as product 1031 and with the endpoints for MIDI. When the
# newer firmware starts, it normally lets go of USB and connects again as product 1033; on a Mac it then gives no
# answer. So here the newer firmware starts without letting go. macOS keeps the connection that it already has, and
# has no more questions for the device. Only in the memory of the device, until it is switched off.
CONNECT = bytes.fromhex('907fd6e04408f0e04404f0e04402f0')   # Let go, and connect under a new name:
STAY = bytes.fromhex('907fd6e04400f0e04404f0e04400f0')      # neither of those.
CHANGES = ((0x01E5, 'c202', 'd202'),        # Do not wait for a first question of the computer.
           (0x029A, '1241de', '000000'),    # Do not answer it: there is none.
           (0x030A, '4408', '4400'))        # Do not let go when the computer is silent for a while.
INPUT, EVEN, ODD = 0x82, 0x02, 0x04         # Where the firmware has its MIDI: all inputs, even and odd cables out.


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


def staying(parts):
    """The firmware that does not let go of USB. Refuses a firmware that has something else in those places."""
    memory = bytearray(INTERNAL_END)
    for address, data in parts:
        memory[address:address + len(data)] = data
    at = memory.find(CONNECT)
    changes = [(at, CONNECT, STAY), *((a, bytes.fromhex(old), bytes.fromhex(new)) for a, old, new in CHANGES)]
    for start, old, new in changes:
        if start < 0 or memory[start:start + len(old)] != old:
            raise Stop('the firmware file is not the one that was expected')
        memory[start:start + len(new)] = new
    return [(address, bytes(memory[address:address + len(data)])) for address, data in parts]


def load(device, files):
    def poke(address, data):
        if device.ctrl_transfer(0x40, 0xA0, address, 0, data, 2000) != len(data):
            raise Stop('the device did not take the firmware')

    for number, parts in enumerate(files, 1):
        poke(CPUCS, b'\x01')           # Hold the processor while its memory changes.
        for address, data in parts:
            poke(address, data)
        for address, data in parts:
            if bytes(device.ctrl_transfer(0xC0, 0xA0, address, 0, len(data), 2000)) != data:
                raise Stop(f'the device did not keep the firmware correctly, at {address:04x}')
        poke(CPUCS, b'\x00')


def usb_log(since, folder):
    """What macOS itself wrote about USB devices since then: all of it in a file, and here every kind of line once."""
    print('\nLooking up what macOS wrote about USB. This can take a minute.', flush=True)
    wanted = 'processID == 0 AND senderImagePath CONTAINS "IOUSBHostFamily"'
    try:
        result = subprocess.run(['/usr/bin/log', 'show', '--info', '--style', 'compact', '--start', since, '--predicate', wanted],
                                capture_output=True, text=True, errors='replace', timeout=120)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f'  not available: {error}')
        return
    (Path(folder).parent / 'usb-log.txt').write_text(result.stdout + result.stderr)
    for line in summary(result.stdout.splitlines()) or ['  nothing']:
        print(line)


def summary(lines, most=30):
    """Lines that differ only in their numbers are one line, with how often."""
    kinds = {}
    for line in lines:
        text = re.sub(r'^\S+ (\S+) +\S+ +', r'\1 ', line)
        kind = re.sub(r'0x[0-9a-f]+|\d+', '#', text)
        first, count = kinds.get(kind, (text, 0))
        kinds[kind] = first, count + 1
    shown = [f'  {first[:260]}' + (f'   (x{count})' if count > 1 else '') for first, count in kinds.values()]
    left = len(shown) - most
    return shown[:most] + ([f'  and {left} other kinds, see usb-log.txt'] if left > 0 else [])


# MIDI in packets of four bytes: three of MIDI, then the cable (high half) and how many bytes count.

def pack(cable, message):
    message = bytes(message)
    return b''.join(message[i:i + 3].ljust(3, b'\0') + bytes([cable << 4 | len(message[i:i + 3])])
                    for i in range(0, len(message), 3))


def unpack(raw):
    raw = bytes(raw)
    return [(raw[i + 3] >> 4, raw[i:i + (raw[i + 3] & 3)]) for i in range(0, len(raw) - 3, 4) if raw[i + 3] & 3]


class Midisport:
    """The device under its first name, 1031."""
    def __init__(self, device):
        self.device, self.sysex, self.heard, self.problem = device, bytearray(), queue.Queue(), None
        self.raw = []                  # The first things it said, to show when it gives no answer.

    def prepare(self):
        """Look whether the device offers its endpoints for MIDI, and take it."""
        try:
            settings = self.device.get_active_configuration()
        except Exception:
            self.device.set_configuration()
            settings = self.device.get_active_configuration()
        found = [(e.bEndpointAddress, e.wMaxPacketSize) for e in settings[(0, 0)]]
        print('  endpoints:', ' '.join(f'{address:02x}/{size}' for address, size in found))
        if not {INPUT, EVEN, ODD} <= {address for address, _ in found}:
            raise Stop('the device does not offer the USB endpoints that are needed')

    def listen(self):
        """One reader that never gives up in the middle: on a Mac a broken off read can lose data."""
        def reader():
            try:
                while True:
                    raw = bytes(self.device.read(INPUT, 64, 0))
                    if len(self.raw) < 6:
                        self.raw.append(raw)
                    for packet in unpack(raw):
                        self.heard.put(packet)
            except Exception as error:
                self.problem = error
        self.problem = None
        threading.Thread(target=reader, daemon=True).start()

    def settings(self):
        """What the device says about itself, or None with the reason on the screen."""
        self.raw.clear()
        try:
            answer = self.ask([*HEAD, SETTINGS_REQUEST, 0xF7], decode_settings)
        except Exception as error:     # Of the USB library, or because reading stopped.
            print(f'  {error}')
            answer = None
        if answer:
            print(f'OK: the device answers. Format {answer["format"]}, program {answer["program"]}')
        else:
            print('  no answer. It said:', ' | '.join(raw.hex(' ') for raw in self.raw) or 'nothing')
        return answer

    def send(self, cable, message):
        self.device.write(ODD if cable % 2 else EVEN, pack(cable, message), 2000)

    def read(self, wait):
        try:
            packets = [self.heard.get(timeout=wait)]
        except queue.Empty:
            if self.problem:
                raise Stop(f'reading from the device stopped: {self.problem}') from None
            return []
        while not self.heard.empty():
            packets.append(self.heard.get())
        return packets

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


def show_inputs(midisport, seconds=LISTEN):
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


def run(find, folder, with_loop=False, sleep=time.sleep):
    """find(product) gives the USB device or None."""
    device = find(WAITING)
    if device is None:
        if find(READY) is not None:
            raise Stop('the device still has other firmware. Switch it off and on')
        raise Stop('no MIDISPORT 8x8/s found on USB. Is it on, connected to this Mac, and is Mode on USB?')
    revision = device.bcdDevice
    print(f'Found: MIDISPORT 8x8/s, revision {revision:04x}')
    if revision not in FIRMWARE:
        raise Stop(f'no firmware is known for revision {revision:04x}')
    files = [parse((Path(folder) / name).read_text()) for name in ('MidiSportLoader.ihx', FIRMWARE[revision])]
    midisport = Midisport(device)
    midisport.prepare()
    midisport.listen()
    print('Asking the device as it is, without loading anything:', flush=True)
    if midisport.settings() is None:
        print('Starting the newer firmware:', flush=True)
        load(device, [files[0], staying(files[1])])
        print('  in the device, read back without errors, and started', flush=True)
        sleep(1.5)
        if midisport.problem:
            midisport.listen()
        if midisport.settings() is None:
            raise Stop('the device gives no answer, with its own firmware or with the newer one')
    programs = [midisport.ask(request(n), lambda raw, n=n: decode(raw, n)) for n in range(1, 9)]
    print(f'{"OK" if None not in programs else "NOT OK"}: {8 - programs.count(None)} of 8 programs read')
    if with_loop:
        print('Cable from OUT 1 to IN 1:')
        print('OK' if loop(midisport) else 'NOT OK: messages are missing')
    else:
        show_inputs(midisport)


def main():
    import libusb_package
    import usb.core

    since, status = time.strftime('%Y-%m-%d %H:%M:%S'), 1
    try:
        run(lambda product: libusb_package.find(idVendor=VENDOR, idProduct=product), sys.argv[1], '--loop' in sys.argv[2:])
        print('\nREADY: this Mac can use the MIDISPORT without a driver')
        status = 0
    except (Stop, usb.core.USBError) as error:
        usb_log(since, sys.argv[1])
        print(f'\nSTOPPED: {error}' if isinstance(error, Stop) else f'\nSTOPPED: macOS or the device refused: {error}')
    sys.stdout.flush()
    os._exit(status)   # The reader is still waiting for MIDI; the end of the program lets go of the device.


if __name__ == '__main__':
    main()
