"""python3 mac/test_trial.py: a simulated device, no Mac and no USB needed."""
import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import trial  # noqa: E402
from patchbay import HEAD, encode  # noqa: E402

SETTINGS = bytes.fromhex('f0 00 01 05 7f 00 00 04 00 02 01 00 00 00 01 00 00 00 00 00 00 00 00 00 0a 05 f7')


def record(address, data, kind=0):
    raw = bytes([len(data), address >> 8, address & 255, kind, *data])
    return ':' + (raw + bytes([-sum(raw) & 255])).hex().upper()


def hexfile(*parts):
    return '\r\n'.join([*(record(*part) for part in parts), record(0, b'', 1), ''])


class Late(Exception):
    pass


class Device:
    """Loads like an EZ-USB chip and answers like the device: the loader first, then the real firmware."""
    def __init__(self, bcd=0x0121, product=0x1031):
        self.bcdDevice, self.product = bcd, product
        self.memory, self.held, self.started, self.queue, self.written = {}, False, [], [], []

    def ctrl_transfer(self, kind, code, address, index, data, timeout):
        assert (kind, code, index) == (0x40, 0xA0, 0)
        if address == trial.CPUCS:
            self.held = data == b'\x01'
            if not self.held:
                self.started.append(dict(self.memory))
                if len(self.started) == 2:
                    self.product = 0x1033
                    raise OSError('gone')
        else:
            assert self.held, 'memory changed while the processor runs'
            self.memory.update({address + i: byte for i, byte in enumerate(data)})
        return len(data)

    def get_active_configuration(self):
        points = [SimpleNamespace(bEndpointAddress=a, wMaxPacketSize=64) for a in (0x81, 0x82, 0x02, 0x84, 0x04)]
        return {(0, 0): points}

    def write(self, endpoint, raw, timeout):
        for cable, data in trial.unpack(raw):
            assert endpoint == (0x04 if cable % 2 else 0x02)
            self.written.append((cable, data))
        message = b''.join(data for _, data in trial.unpack(raw))
        if message[:9] == bytes(HEAD):
            answer = SETTINGS if message[9] == 0x42 else bytes(encode(message[10], [[n] for n in range(1, 9)]))
            packets = trial.pack(8, answer)
            self.queue += [trial.pack(8, [0xF1, 0x05]) + packets[:20], trial.pack(0, [0xF8]) + packets[20:]]
        else:
            self.queue.append(raw)     # The cable from OUT 1 to IN 1.

    def read(self, endpoint, size, wait):
        assert endpoint == 0x81
        if not self.queue:
            raise Late
        return self.queue.pop(0)


class TrialTest(unittest.TestCase):
    def go(self, device, **options):
        with TemporaryDirectory() as folder:
            Path(folder, 'MidiSportLoader.ihx').write_text(hexfile((0, b'\x02\x01'), (0x1700, b'\x09')))
            Path(folder, 'MidiSport8x8-2.21.ihx').write_text(hexfile((0, b'\x02\x07'), (0x26C, b'\xe4\x90'), (0x26E, b'\x7f\xd6\xe0')))
            out = io.StringIO()
            with redirect_stdout(out):
                trial.run(lambda product: device if device and device.product == product else None, Late, folder,
                          with_loop=True, sleep=lambda _: None,
                          **{'look': lambda: [(device.product, device.bcdDevice, 'MIDISPORT')], **options})
        return out.getvalue()

    def test_loads_reads_and_loops(self):
        device = Device()
        text = self.go(device)
        self.assertEqual([memory[1] for memory in device.started], [1, 7])
        self.assertEqual(bytes(device.started[1][a] for a in range(0x26C, 0x271)).hex(), 'e40201fde0')
        self.assertIn('Format 25, program 5', text)
        self.assertIn('8 of 8 programs', text)
        self.assertIn('200 of 200', text)
        control = b''.join(data for cable, data in device.written if cable == 8)
        asked = [message[9] for message in control.split(b'\xf7')[:-1]]
        self.assertEqual(asked, [0x42] + [0x41] * 8, 'only questions, no program written')

    def test_never_loads_twice(self):
        device = Device(product=0x1033)
        self.assertIn('already loaded', self.go(device))
        self.assertEqual(device.started, [])

    def test_tells_what_macos_sees_when_it_stays_away(self):
        clock, out = iter(range(0, 1000, 5)), io.StringIO()
        views = iter([[(0x1031, 0x0110, 'USB Device')], []] + [[]] * 100)
        with redirect_stdout(out), self.assertRaises(trial.Stop):
            trial.wait_for_return(lambda: next(views), lambda _: None, lambda: next(clock))
        self.assertIn('sees: 1031 revision 0110', out.getvalue())
        self.assertEqual(out.getvalue().count('no MIDISPORT'), 1)
        self.assertEqual(out.getvalue().count('Unplug'), 1)

    def test_refuses_another_firmware(self):
        with self.assertRaises(trial.Stop):
            trial.patient([(0x26D, b'\x90\x7f\xd7')])

    def test_log_shows_every_kind_once(self):
        lines = [f'2026-12-29 10:50:0{n}.123 Df kernel[0:{n}a] port {n} failed 0xe00{n}' for n in range(3)] + ['other']
        self.assertEqual(len(trial.summary(lines)), 2, trial.summary(lines))
        self.assertIn('(x3)', trial.summary(lines)[0])
        self.assertEqual(len(trial.summary([chr(97 + n) for n in range(9)], most=4)), 5)

    def test_starts_again_when_the_library_misses_it(self):
        device, again = Device(), []
        with TemporaryDirectory() as folder, redirect_stdout(io.StringIO()), self.assertRaises(trial.Stop):
            for name in ('MidiSportLoader.ihx', 'MidiSport8x8-2.21.ihx'):
                Path(folder, name).write_text(hexfile((0, b'\x02'), (0x26D, b'\x90\x7f\xd6')))
            trial.run(lambda product: device if product == 0x1031 == device.product else None, Late, folder,
                      sleep=lambda _: None, look=lambda: [(device.product, 0, '')], afresh=lambda: again.append(1))
        self.assertEqual(again, [1])

    def test_reads_what_macos_tells(self):
        tree = {'IORegistryEntryName': 'Root', 'IORegistryEntryChildren': [
            {'idVendor': 1, 'IORegistryEntryChildren': [{'idVendor': 0x0763, 'idProduct': 0x1033, 'bcdDevice': 1, 'IORegistryEntryName': 'M'}]}]}
        for raw, wanted in ((trial.plistlib.dumps(tree), [(0x1033, 1, 'M')]), (trial.plistlib.dumps([tree]), [(0x1033, 1, 'M')]), (b'', [])):
            with patch.object(trial.subprocess, 'run', return_value=SimpleNamespace(stdout=raw)):
                self.assertEqual(trial.on_usb(), wanted)

    def test_only_known_revisions(self):
        with self.assertRaises(trial.Stop):
            self.go(Device(bcd=0x0130))
        with self.assertRaises(trial.Stop):
            self.go(None)

    def test_refuses_a_damaged_file(self):
        good = hexfile((0, b'\x02'))
        self.assertEqual(trial.parse('\n# note\n' + good), [(0, b'\x02')])
        for bad in (good.replace('02', '03', 1), good.splitlines()[0], hexfile((0x1B3F, b'\1\2')), '<html>'):
            with self.assertRaises(trial.Stop):
                trial.parse(bad)

    def test_packets(self):
        self.assertEqual(trial.pack(8, [0xF0, 1, 2, 0xF7]), bytes([0xF0, 1, 2, 0x83, 0xF7, 0, 0, 0x81]))
        self.assertEqual(trial.unpack(trial.pack(2, [0x90, 60, 1]) + bytes(4)), [(2, b'\x90\x3c\x01')])


if __name__ == '__main__':
    unittest.main()
