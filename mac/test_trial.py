"""python3 mac/test_trial.py: a simulated device, no Mac and no USB needed."""
import io
import queue
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import trial  # noqa: E402
from patchbay import HEAD, encode  # noqa: E402

SETTINGS = bytes.fromhex('f0 00 01 05 7f 00 00 04 00 02 01 00 00 00 01 00 00 00 00 00 00 00 00 00 0a 05 f7')


def record(address, data, kind=0):
    raw = bytes([len(data), address >> 8, address & 255, kind, *data])
    return ':' + (raw + bytes([-sum(raw) & 255])).hex().upper()


def hexfile(*parts):
    return '\r\n'.join([*(record(*part) for part in parts), record(0, b'', 1), ''])


FIRMWARE = {0x01E5: 'c202', 0x029A: '1241de', 0x030A: '4408', 0x109D: trial.CONNECT.hex()}


class Setting(list):
    def __init__(self, number, *points):
        super().__init__(SimpleNamespace(bEndpointAddress=a, wMaxPacketSize=64) for a in points)
        self.bInterfaceNumber, self.bAlternateSetting = 0, number


class Device:
    """Loads like an EZ-USB chip and answers like the device: the loader first, then the real firmware."""
    settings = [Setting(0), Setting(1, 0x82, 0x02, 0x84, 0x04)]

    def __init__(self, bcd=0x0121, product=0x1031, forgets=None):
        self.bcdDevice, self.product, self.forgets = bcd, product, forgets
        self.memory, self.held, self.started, self.written, self.setting = {}, False, [], [], 0
        self.queue = queue.Queue()

    def ctrl_transfer(self, kind, code, address, index, data, timeout):
        assert code == 0xA0 and index == 0
        if kind == 0xC0:
            return [self.memory.get(address + i, 0) for i in range(data)]
        assert kind == 0x40
        if address == trial.CPUCS:
            self.held = data == b'\x01'
            if not self.held:
                assert self.setting == 1, 'started before the endpoints were there'
                self.started.append(dict(self.memory))
        else:
            assert self.held, 'memory changed while the processor runs'
            self.memory.update({address + i: byte for i, byte in enumerate(data) if address + i != self.forgets})
        return len(data)

    def get_active_configuration(self):
        return self.settings

    def set_interface_altsetting(self, interface, setting):
        self.setting = setting

    def write(self, endpoint, raw, timeout):
        assert len(self.started) == 2
        for cable, data in trial.unpack(raw):
            assert endpoint == (0x04 if cable % 2 else 0x02)
            self.written.append((cable, data))
        message = b''.join(data for _, data in trial.unpack(raw))
        if message[:9] == bytes(HEAD):
            answer = SETTINGS if message[9] == 0x42 else bytes(encode(message[10], [[n] for n in range(1, 9)]))
            packets = trial.pack(8, answer)
            self.queue.put(trial.pack(8, [0xF1, 0x05]) + packets[:20])
            self.queue.put(trial.pack(0, [0xF8]) + packets[20:])
        else:
            self.queue.put(raw)        # The cable from OUT 1 to IN 1.

    def read(self, endpoint, size, wait):
        assert (endpoint, wait) == (0x82, 0)
        return self.queue.get()


class TrialTest(unittest.TestCase):
    def go(self, device):
        with TemporaryDirectory() as folder:
            Path(folder, 'MidiSportLoader.ihx').write_text(hexfile((0, b'\x02\x01'), (0x1700, b'\x09')))
            Path(folder, 'MidiSport8x8-2.21.ihx').write_text(
                hexfile((0, b'\x02\x07'), *((a, bytes.fromhex(data)) for a, data in FIRMWARE.items())))
            out = io.StringIO()
            with redirect_stdout(out):
                trial.run(lambda product: device if device and device.product == product else None, folder,
                          with_loop=True, sleep=lambda _: None)
        return out.getvalue()

    def test_loads_reads_and_loops(self):
        device = Device()
        text = self.go(device)
        self.assertEqual([memory[1] for memory in device.started], [1, 7])
        memory = device.started[1]
        self.assertEqual([memory[a] for a in (0x1E5, 0x29A, 0x29B, 0x29C, 0x30B)], [0xD2, 0, 0, 0, 0])
        self.assertEqual(bytes(memory[0x109D + i] for i in range(15)), trial.STAY)
        self.assertIn('Format 25, program 5', text)
        self.assertIn('8 of 8 programs', text)
        self.assertIn('200 of 200', text)
        control = b''.join(data for cable, data in device.written if cable == 8)
        asked = [message[9] for message in control.split(b'\xf7')[:-1]]
        self.assertEqual(asked, [0x42] + [0x41] * 8, 'only questions, no program written')

    def test_stops_when_something_is_different(self):
        no_endpoints = Device()
        no_endpoints.settings = [Setting(0), Setting(1, 0x81)]
        for device in (None, Device(bcd=0x0130), Device(product=0x1033), Device(forgets=0x1700), no_endpoints):
            with self.assertRaises(trial.Stop):
                self.go(device)
            self.assertLess(len(device.started) if device else 0, 2)

    def test_refuses_another_firmware(self):
        parts = [(a, bytes.fromhex(data)) for a, data in FIRMWARE.items()]
        self.assertEqual([a for a, _ in trial.staying(parts)], list(FIRMWARE))
        for i in range(len(parts)):
            with self.assertRaises(trial.Stop):
                trial.staying(parts[:i] + parts[i + 1:])

    def test_tells_when_reading_stops(self):
        midisport = trial.Midisport(Device())
        midisport.problem = OSError('gone')
        with self.assertRaises(trial.Stop):
            midisport.read(.01)

    def test_log_shows_every_kind_once(self):
        lines = [f'2026-12-29 10:50:0{n}.123 Df kernel[0:{n}a] port {n} failed 0xe00{n}' for n in range(3)] + ['other']
        self.assertEqual(len(trial.summary(lines)), 2)
        self.assertIn('(x3)', trial.summary(lines)[0])
        self.assertEqual(len(trial.summary([chr(97 + n) for n in range(9)], most=4)), 5)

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
