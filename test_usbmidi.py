"""python3 -m unittest: a simulated MIDISPORT on USB. No Mac, no device and no USB library needed."""
import io
import json
import queue
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import patchbay
import usbmidi
from patchbay import HEAD, Live, Patchbay, encode, no_live
from usbmidi import Parser, UsbMidi, pack, unpack

sys.path.insert(0, str(Path(__file__).with_name('mac')))
import writetest  # noqa: E402

SETTINGS = bytes.fromhex('f0 00 01 05 7f 00 00 04 00 02 01 00 00 00 01 00 00 00 00 00 00 00 00 00 0a 07 f7')


class Pipes:
    """The transfers with the simulated device below, one at a time."""

    def __init__(self, device):
        self.device = device

    def start(self, heard, gone):
        def run():
            try:
                while True:
                    heard(self.device.read(0x82, 64, 0))
            except OSError as problem:
                gone(problem)
        threading.Thread(target=run, daemon=True).start()

    def write(self, endpoint, raw):
        self.device.write(endpoint, raw, 1000)


class Device:
    """Answers on the control port, keeps programs, and has a cable from every output to the input with that number."""

    def __init__(self, points=(0x82, 0x84, 0x02, 0x86, 0x04), broken=None):
        self.points, self.broken, self.said = points, broken, queue.Queue()
        self.programs = {n: bytes(encode(n, [[n]] + [[] for _ in range(7)])) for n in range(1, 9)}
        self.parsers, self.sizes, self.writes = [Parser() for _ in range(9)], [], 0

    def get_active_configuration(self):
        return {(0, 0): [SimpleNamespace(bEndpointAddress=point) for point in self.points]}

    def read(self, endpoint, size, timeout):
        assert (endpoint, timeout) == (0x82, 0)
        raw = self.said.get()
        if raw is None:
            raise OSError('gone')
        return raw

    def write(self, endpoint, raw, timeout):
        self.sizes.append(len(raw))
        for cable, piece in unpack(raw):
            assert endpoint == (0x04 if cable % 2 else 0x02)
            for message in self.parsers[cable].feed(piece):
                self.hear(cable, bytes(message))

    def hear(self, cable, message):
        if cable == 8 and message[:9] == bytes(HEAD):
            if message[9] == 0x01:
                self.writes += 1
                if self.writes != self.broken:
                    self.programs[message[10]] = message
                return
            message = SETTINGS if message[9] == 0x42 else self.programs[message[10]]
        raw = pack(cable, message)
        for i in range(0, len(raw), 20):   # In pieces, with clock from another input in between.
            self.said.put(raw[i:i + 20] + pack(0, b'\xf8'))


def until(true, seconds=3):
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() > end:
            raise AssertionError('did not happen')
        time.sleep(.005)


class UsbTests(unittest.TestCase):
    def setUp(self):
        self.device, self.here, self.released = Device(), True, []
        self.midi = UsbMidi(lambda: [self.device] if self.here else [], self.released.append, Pipes)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'patchbay.json'
        self.addCleanup(lambda: self.device.said.put(None))

    def test_pieces_become_messages(self):
        parser = Parser()
        # As a real device gave them: a note in two pieces, then one without its status.
        self.assertEqual([parser.feed(bytes.fromhex(one)) for one in ('94 24', '37', '84 24 40', '27', 'f8 40')],
                         [[], [[0x94, 0x24, 0x37]], [[0x84, 0x24, 0x40]], [], [[0xF8], [0x84, 0x27, 0x40]]])
        self.assertEqual(parser.feed(b'\xf0\x01\xfe\x02\xf7\x05\xc1\x07\x08\xf6\xf2\x01\x02\x03\xfa'),
                         [[0xFE], [0xF0, 1, 2, 0xF7], [0xC1, 7], [0xC1, 8], [0xF6], [0xF2, 1, 2], [0xFA]])

    def test_packets(self):
        self.assertEqual(pack(8, b'\xf0\1\2\xf7'), bytes([0xF0, 1, 2, 0x83, 0xF7, 0, 0, 0x81]))
        self.assertEqual(unpack(pack(3, b'\x90\1\2') + bytes(4)), [(3, b'\x90\1\2')])

    def test_reads_and_writes_programs(self):
        one = Patchbay(self.midi, self.path)
        self.assertEqual(one.look(), dict(format='25', program=7))
        one.read()
        self.assertEqual(one.snapshot()['routes'][2], [[3]] + [[] for _ in range(7)])
        one.write(encode(3, [[1, 8]] + [[] for _ in range(7)]))
        self.assertEqual((one.written, one.snapshot()['routes'][2][0]), (3, [1, 8]))
        self.assertLessEqual(max(self.device.sizes), 8, 'at most two packets for a port in one transfer')
        self.assertEqual(self.midi.connected().listeners, [], 'every port is closed again')

    def test_inputs_leave_out_clock(self):
        ports = self.midi.open_inputs()
        self.device.hear(4, b'\xf8')
        self.device.hear(4, b'\x90\1\2')
        until(lambda: ports[5].kept)
        self.assertEqual([ports[5].get_message(), ports[5].get_message()], [([0x90, 1, 2], 0), None])
        self.assertEqual(len(ports), 8)

    def test_live_and_coming_back(self):
        live = Live(self.midi, Patchbay(self.midi, self.path))
        with redirect_stdout(io.StringIO()):
            live.start()
            self.addCleanup(live.stop)
            live.set(dict(no_live(), on=True, routes=[[] for _ in range(4)] + [[2]] + [[] for _ in range(3)]))
            until(lambda: live.ready)
            self.device.hear(4, b'\x90\1\2')
            until(lambda: self.midi.sent()[2] == 3)
            first, self.here = self.device, False
            first.said.put(None)
            until(lambda: first in self.released)
            self.assertEqual((self.midi.devices(), self.midi.present()), ([], False))
            live.wake.set()
            until(lambda: not live.ready)
            self.device, self.here = Device(), True
            live.wake.set()
            until(lambda: live.ready)
            self.device.hear(4, b'\x90\3\4')
            until(lambda: self.midi.sent()[2] >= 3)
        self.assertEqual(self.midi.devices(), [2])

    def test_refuses_what_it_does_not_know(self):
        self.device = Device(points=(0x81, 0x02))
        with self.assertRaises(RuntimeError):
            self.midi.present()
        self.assertEqual(self.released, [self.device])
        with self.assertRaisesRegex(RuntimeError, 'two'):
            UsbMidi(lambda: [Device(), Device()], self.released.append).devices()
        self.here = False
        with self.assertRaisesRegex(RuntimeError, 'not found'):
            self.midi.open_control()

    def test_choices_for_this_computer(self):
        with patch.object(sys, 'platform', 'darwin'):
            with patch.dict(sys.modules, {'libusb_package': None}), self.assertRaisesRegex(SystemExit, 'mac/install.sh'):
                patchbay.system_midi()
            with patch.dict(sys.modules, {'libusb_package': SimpleNamespace(), 'usb': SimpleNamespace(core=1), 'usb.core': SimpleNamespace()}):
                self.assertIsInstance(patchbay.system_midi(), usbmidi.UsbMidi)

    def write_test(self):
        kept, out = [], io.StringIO()
        with redirect_stdout(out):
            good = writetest.test(Patchbay(self.midi, self.path, sleep=lambda _: time.sleep(.002)), kept.append)
        return good, kept, out.getvalue()

    def test_write_test_puts_everything_back(self):
        before = dict(self.device.programs)
        good, kept, text = self.write_test()
        self.assertTrue(good, text)
        self.assertEqual((self.device.programs, self.device.writes, len(kept[0])), (before, 3, 8))

    def test_write_test_tells_when_writing_fails(self):
        before = dict(self.device.programs)
        self.device.broken = 2
        good, _, text = self.write_test()
        self.assertFalse(good)
        self.assertIn('NOT OK', text)
        self.assertEqual(self.device.programs, before)

    def test_the_whole_editor(self):
        editor = patchbay.Editor(self.midi, self.path)
        threading.Thread(target=editor.server.serve_forever, daemon=True).start()
        editor.start()
        ask = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

        def state():
            with ask(f'http://127.0.0.1:{editor.port}/state') as answer:
                return json.load(answer)
        until(lambda: state()['present'] and state()['settings'])
        self.assertEqual(state()['settings'], dict(format='25', program=7))
        self.assertEqual(state()['lit_out'], [False] * 8)
        editor.stop()
        editor.server.shutdown()
        editor.server.server_close()


if __name__ == '__main__':
    unittest.main()
