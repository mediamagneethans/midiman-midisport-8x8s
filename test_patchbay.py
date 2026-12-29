"""python3 -m unittest: no device and no python-rtmidi needed."""
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import patchbay

patchbay.LINUX = False  # Ask the simulated ports, not the files of this computer.
from patchbay import Lamps, Live, Midi, Patchbay, decode, decode_settings, encode, find, host_ok, input_pattern, no_live, request, sent_bytes

NAMES = ['Midi Through:Midi Through Port-0 14:0', *(f'MidiSport 8x8:MidiSport 8x8 MIDI {n} 36:{n - 1}' for n in range(1, 9)),
         'MidiSport 8x8:MidiSport 8x8 Control 36:8']
STRAIGHT = [[n] for n in range(1, 9)]


def settings(rate, program=2):
    """As a real MIDISPORT 8x8/s gave it, with this frame rate and program."""
    raw = bytearray.fromhex('f0 00 01 05 7f 00 00 04 00 02 01 00 00 00 00 00 00 00 00 00 00 00 00 00 0a 02 f7')
    raw[14], raw[25] = rate, program
    return bytes(raw)


class Device:
    """The control port, with eight programs behind it. Like python-rtmidi, it can be opened as both."""
    def __init__(self, keeps=lambda message: message):
        self.kept = {n: encode(n, STRAIGHT) for n in range(1, 9)}
        self.settings = settings(1)
        self.keeps, self.sent, self.waiting, self.open, self.silent = keeps, [], [], 0, False

    def open_control(self):
        self.open += 2
        return self, self

    def close(self, port):
        self.open -= 1

    def send_message(self, message):
        message = tuple(message)
        self.sent.append(message)
        if message[9] == 1:
            self.kept[message[10]] = self.keeps(message)
        elif self.silent:
            return
        elif message[9] == 0x42:
            self.waiting += [([0xF1, 0], 0), (list(self.settings), 0)]
        else:
            self.waiting += [([0xF1, 0], 0), (list(self.kept[message[10]]), 0)]

    def get_message(self):
        return self.waiting.pop(0) if self.waiting else None


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'new' / 'patchbay.json'
        self.time = 0

    def bay(self, device):
        def sleep(seconds):
            self.time += seconds
        return Patchbay(device, self.path, lambda: self.time, sleep)


class LookTests(Base):
    def test_look(self):
        device = Device()
        bay = self.bay(device)
        self.assertEqual(bay.look(), dict(format='25', program=2))
        self.assertEqual([message[9:] for message in device.sent], [(0x42, 0xF7)])
        device.settings = settings(4, 5)
        with bay.line:  # Busy with a program: asks nothing.
            self.assertEqual(bay.look(), dict(format='25', program=2))
        self.assertEqual(len(device.sent), 1)
        self.assertEqual(bay.look(), dict(format='29.97', program=5))
        device.silent = True
        self.assertIsNone(bay.look())
        self.assertEqual(device.open, 0)


class MessageTests(unittest.TestCase):
    def test_known_messages(self):
        self.assertEqual(bytes(request(3)).hex(), 'f00001057f000004004103f7')
        self.assertEqual(encode(1, [[1, 3]] + [[]] * 7)[11:13], (5, 0))
        self.assertEqual(encode(1, STRAIGHT)[11:-1], (1, 0, 2, 0, 4, 0, 8, 0, 0, 1, 0, 2, 0, 4, 0, 8))

    def test_there_and_back(self):
        for routes in (STRAIGHT, [[]] * 8, [[8, 1], [5, 4]] + [list(range(1, 9))] * 6):
            self.assertEqual(decode(encode(3, routes), 3), [sorted(outs) for outs in routes])

    def test_settings(self):
        self.assertEqual([decode_settings(settings(n))['format'] for n in range(6)], ['24', '25', '30D', '30', '29.97', None])
        self.assertEqual([decode_settings(settings(1, n))['program'] for n in (0, 1, 5, 8, 9)], [None, 1, 5, 8, None])
        for raw in (encode(1, STRAIGHT), settings(1)[:-1], ()):
            self.assertIsNone(decode_settings(raw))

    def test_wrong(self):
        good = encode(1, STRAIGHT)
        for raw in (encode(2, STRAIGHT), good[:-1], (*good[:11], 16, *good[12:]), request(1), ()):
            self.assertIsNone(decode(raw, 1))
        for number, routes in ((0, STRAIGHT), (9, STRAIGHT), (True, STRAIGHT), (1, STRAIGHT[:7]), (1, [[9]] * 8), (1, [['1']] * 8), (1, None)):
            with self.assertRaises(ValueError):
                encode(number, routes)

    def test_the_ports(self):
        self.assertEqual(find(NAMES, Midi().control), NAMES[-1])
        self.assertEqual([find(NAMES, input_pattern(n)) for n in range(1, 9)], NAMES[1:9])
        self.assertIsNone(find(NAMES * 2, Midi().control))  # Two devices.
        self.assertEqual(find(NAMES + ['SMPTE Port'], Midi('SMPTE Port').control), 'SMPTE Port')


class PatchbayTests(Base):
    def test_reading_changes_nothing(self):
        device = Device()
        bay = self.bay(device)
        bay.run()
        self.assertEqual((bay.error, device.sent, device.open), (None, [request(n) for n in range(1, 9)], 0))
        self.assertEqual(self.bay(None).snapshot()['routes'], [STRAIGHT] * 8)

    def test_writes_one_program(self):
        device = Device()
        bay = self.bay(device)
        bay.run()
        del device.sent[:]
        new = encode(3, [[1, 8]] * 8)
        bay.run(new)
        self.assertEqual((bay.error, bay.written, device.sent, device.open), (None, 3, [request(3), new, request(3)], 0))
        bay.run()
        again = self.bay(None).snapshot()
        self.assertEqual(again['routes'], [STRAIGHT] * 2 + [[[1, 8]] * 8] + [STRAIGHT] * 5)

    def test_what_the_device_did_not_keep_is_told(self):
        bay = self.bay(Device(lambda message: encode(message[10], STRAIGHT)))
        bay.run()
        before = bay.last
        bay.run(encode(2, [[]] * 8))
        self.assertIn('Not written', bay.error)
        self.assertEqual((bay.written, bay.last), (None, before))

    def test_nothing_is_written_without_reading_or_an_answer(self):
        device = Device()
        bay = self.bay(device)
        with self.assertRaises(RuntimeError):
            bay.start(1, STRAIGHT)
        self.assertEqual((device.sent, bay.busy), ([], None))
        bay.run()
        del device.sent[:]
        device.silent = True
        bay.run(encode(1, [[]] * 8))
        self.assertEqual((device.sent, device.open), ([request(1)], 0))
        self.assertIn('no answer', bay.error)

    def test_a_broken_file_is_not_written_over(self):
        self.path.parent.mkdir()
        self.path.write_text('{"last": 3}')
        bay = self.bay(Device())
        for work in (bay.start, lambda: bay.rename(patchbay.no_names())):
            with self.assertRaises(RuntimeError):
                work()
        self.assertEqual(self.path.read_text(), '{"last": 3}')

    def test_names(self):
        bay = self.bay(Device())
        names = dict(inputs=['Keys '] + [''] * 7, outputs=[''] * 8)
        bay.rename(names)
        self.assertEqual(self.bay(None).names['inputs'][0], 'Keys')
        for wrong in (None, {}, dict(names, inputs=['']), dict(names, inputs=['x' * 25] + [''] * 7), dict(names, more=[''] * 8)):
            with self.assertRaises(ValueError):
                bay.rename(wrong)


class FakeRtmidi:
    """python-rtmidi that counts what is open."""
    def __init__(self):
        outer = self
        self.clients, self.names, self.broken, self.sent = [], list(NAMES), None, []

        class Port:
            def __init__(self):
                outer.clients.append(self)
                self.queue = []

            def get_ports(self):
                return list(outer.names)

            def ignore_types(self, **kinds):
                self.kinds = kinds

            def open_port(self, index):
                self.index = index
                if index == outer.broken:
                    raise SystemError('broken')

            def get_message(self):
                return self.queue.pop(0) if self.queue else None

            def set_callback(self, call):
                self.call = call

            def cancel_callback(self):
                self.call = None

            def send_message(self, message):
                outer.sent.append((self.index, tuple(message)))

            def close_port(self):
                pass

            def delete(self):
                outer.clients.remove(self)

        self.MidiIn = self.MidiOut = Port


class PortTests(unittest.TestCase):
    def setUp(self):
        self.rtmidi = FakeRtmidi()
        patcher = patch.dict(sys.modules, rtmidi=self.rtmidi)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_nothing_stays_open(self):
        midi = Midi()
        for port in midi.open_control():
            self.assertEqual(port.index, 9)
            midi.close(port)
        for broken in (None, 5):
            self.rtmidi.broken = broken
            if broken:
                with self.assertRaises(SystemError):
                    midi.open_inputs()
            else:
                for port in midi.open_inputs().values():
                    midi.close(port)
        self.rtmidi.broken = 9
        with self.assertRaises(SystemError):
            midi.open_control()
        self.rtmidi.names = NAMES[:3]
        with self.assertRaises(RuntimeError):
            midi.open_control()
        self.assertEqual(self.rtmidi.clients, [])

    def test_what_linux_counts(self):
        def card(number, usb, counts):
            folder = cards / f'card{number}'
            folder.mkdir()
            (folder / 'usbid').write_text(usb + '\n')
            (folder / 'usbbus').write_text('001/005\n')
            # As written by sound/core/rawmidi.c, with one output in use.
            (folder / 'midi0').write_text('MidiSport 8x8\n\nType: Legacy\n' + ''.join(
                f'Output {i}\n  Tx bytes     : {count}\n' + ('  Owner PID    : 9\n  Mode         : native\n  Buffer size  : 4096\n  Avail        : 4096\n' if i == 1 else '')
                for i, count in enumerate(counts)) + 'Input 0\n  Rx bytes     : 77\n')
        with tempfile.TemporaryDirectory() as folder:
            cards = Path(folder)
            self.assertEqual(sent_bytes(cards), {})
            card(0, '1234:5678', [5])
            (cards / 'card1').mkdir()  # Not on USB.
            self.assertEqual(sent_bytes(cards), {})
            card(2, '0763:1033', [0, 12, 0, 0, 3, 0, 0, 0, 99])  # The ninth is the control port.
            self.assertEqual(sent_bytes(cards), {1: 0, 2: 12, 3: 0, 4: 0, 5: 3, 6: 0, 7: 0, 8: 0})
            with patch.object(patchbay, 'CARDS', cards), patch.object(patchbay, 'LINUX', True):
                before = Midi().devices()  # Without asking python-rtmidi, which is not there.
                self.assertEqual(len(before), 1)
                (cards / 'card2' / 'usbbus').write_text('001/006\n')  # Connected again.
                self.assertNotEqual(Midi().devices(), before)
            card(3, '0763:1033', [0] * 9)
            self.assertEqual(sent_bytes(cards), {})
        self.assertEqual(sent_bytes(Path('/does/not/exist')), {})

    def test_the_lamps_at_the_outputs(self):
        clock, sent = [0.0], {n: 100 for n in range(1, 9)}
        lamps = Lamps(Midi(), lambda: clock[0], lambda: dict(sent))
        self.assertIsNone(lamps.lit_out())
        lamps._count()
        self.assertEqual(lamps.lit_out(), [False] * 8)  # What went before does not count.
        sent[3] = 103
        lamps._count()
        self.assertEqual(lamps.lit_out(), [n == 3 for n in range(1, 9)])
        clock[0] = 2
        lamps._count()
        self.assertEqual(lamps.lit_out(), [False] * 8)
        sent.update({3: 0})  # Counted from nothing again.
        lamps._count()
        self.assertTrue(lamps.lit_out()[2])
        sent.clear()
        lamps._count()
        self.assertIsNone(lamps.lit_out())

    def test_the_lamps_while_live_is_on(self):
        class On:
            on, heard = True, {3: 0.0}
        lamps, stop, clients = Lamps(Midi(), lambda: 0.0, live=On), threading.Event(), []
        lamps.watch()

        def wait(seconds):
            clients.append(len(self.rtmidi.clients))
            stop.set()
        lamps.wake.wait = wait
        lamps.run(stop)
        self.assertEqual((clients, lamps.present), ([0], True))
        self.assertEqual(lamps.lit(), [n == 3 for n in range(1, 9)])

    def test_the_lamps(self):
        clock, seen, stop = [0.0], [], threading.Event()
        lamps = Lamps(Midi(), lambda: clock[0])
        lamps.watch()

        def wait(seconds):
            clock[0] += 1
            seen.append((len(self.rtmidi.clients), lamps.present, lamps.lit()[4]))
            if clock[0] == 2:
                next(p for p in self.rtmidi.clients if p.index == 5).queue.append(([0x90, 60, 1], 0))
            if clock[0] == 3:
                self.rtmidi.names = NAMES[:1]  # Unplugged.
            if clock[0] == 12:
                stop.set()
        lamps.wake.wait = wait
        lamps.run(stop)
        self.assertEqual(seen[0], (8, True, False))
        self.assertTrue(seen[2][2] or lamps.heard)
        self.assertEqual(seen[-1][:2], (0, False))
        self.assertEqual(self.rtmidi.clients, [])


def plan(on=True, clock=(), start=(), **routes):
    """Input n to outputs: n1=[2, 3]. clock and start: the outputs where they are off."""
    return dict(on=on, routes=[routes.get(f'n{n}', []) for n in range(1, 9)],
                clock=[n not in clock for n in range(1, 9)], start=[n not in start for n in range(1, 9)], program=[True] * 8, channels=no_live()['channels'])


class LiveTests(Base):
    def setUp(self):
        super().setUp()
        self.live = Live(None, self.bay(Device()), lambda: self.time)
        self.sent = []

        class Out:
            def __init__(port, number):
                port.number = number

            def send_message(port, message):
                self.sent.append((port.number, *message))
        self.live.outs = {n: Out(n) for n in range(1, 9)}

    def after(self, *items):
        """What goes out after these messages (input, *bytes) and plans."""
        self.sent.clear()
        for item in items:
            self.live.take(('plan', item) if type(item) is dict else ('midi', item[0], list(item[1:])))
        return list(self.sent)

    def test_the_cables(self):
        self.assertEqual(self.after((1, 0x90, 60, 9)), [])  # Off.
        self.assertEqual(self.after(plan(n1=[2, 5], n3=[2]), (1, 0x90, 60, 9), (3, 0xF0, 1, 2, 0xF7), (4, 0x90, 60, 9)),
                         [(2, 0x90, 60, 9), (5, 0x90, 60, 9), (2, 0xF0, 1, 2, 0xF7)])

    def test_the_filters(self):
        song = [(1, 0xFA), (1, 0xF8), (1, 0xF2, 0, 0), (1, 0xFB), (1, 0xC0, 3), (1, 0xFC)]
        self.assertEqual(self.after(plan(n1=[1, 2, 3], clock=[2], start=[2, 3]), *song),
                         [(1, 0xFA), (1, 0xF8), (3, 0xF8), (1, 0xF2, 0, 0), (1, 0xFB), (1, 0xC0, 3), (2, 0xC0, 3), (3, 0xC0, 3), (1, 0xFC)])
        self.assertEqual(self.after(plan(n1=[2], clock=[2]), *song), [(2, 0xC0, 3)])  # No clock is no Start either.

    def test_program_changes(self):
        one = dict(plan(n1=[1, 2]), program=[False] + [True] * 7)
        self.assertEqual(self.after(one, (1, 0xC3, 5), (1, 0x93, 60, 9), (1, 0xB3, 0, 1)),
                         [(2, 0xC3, 5), (1, 0x93, 60, 9), (2, 0x93, 60, 9), (1, 0xB3, 0, 1), (2, 0xB3, 0, 1)])
        self.live.clock = False  # Also when another program sends the clock.
        self.assertEqual(self.after((1, 0xC3, 5)), [(2, 0xC3, 5)])

    def test_a_plan_without_program_changes(self):
        old = {key: value for key, value in no_live().items() if key != 'program'}
        self.assertEqual(patchbay.check_live(old)['program'], [True] * 8)
        self.live.set(dict(no_live(), program=[False] * 8))
        self.live.set(old)  # Another program that does not know the switch leaves it alone.
        self.assertEqual(self.live.patchbay.live['program'], [False] * 8)
        with self.assertRaises(ValueError):
            self.live.set(dict(old, program=[1] * 8))

    def test_the_channels(self):
        only = no_live()['channels']
        only = [only[0], [1, 10], [], *only[3:]]
        one = dict(plan(n1=[1, 2, 3], n4=[2]), channels=only)
        self.assertEqual(self.after(one, (1, 0x91, 60, 9), (1, 0x99, 36, 9), (1, 0xF8), (1, 0xF0, 1, 0xF7)),
                         [(1, 0x91, 60, 9), (1, 0x99, 36, 9), (2, 0x99, 36, 9), (1, 0xF8), (2, 0xF8), (3, 0xF8),
                          (1, 0xF0, 1, 0xF7), (2, 0xF0, 1, 0xF7), (3, 0xF0, 1, 0xF7)])
        self.after((4, 0x99, 36, 9), (1, 0x90, 60, 9), (1, 0xB9, 64, 127))
        # A channel that is switched off ends its notes once, and only those.
        self.assertEqual(self.after(dict(one, channels=[only[0], [1], *only[2:]])), [(2, 0xB9, 64, 0), (2, 0x89, 36, 64)])
        self.assertEqual(self.after((1, 0x89, 36, 0), (1, 0x80, 60, 0)), [(1, 0x89, 36, 0), (1, 0x80, 60, 0), (2, 0x80, 60, 0)])

    def test_clock_from_another_program(self):
        self.live.clock = False
        self.assertEqual(self.after(plan(n1=[1], n2=[1]), (1, 0xF8), (2, 0xF8), (1, 0xFA), (1, 0xFC), (1, 0xC0, 3)), [(1, 0xC0, 3)])
        self.assertEqual((self.live.snapshot()['double'], self.live.snapshot()['clock_elsewhere']), ([], True))

    def test_never_round(self):
        names = patchbay.no_names()
        names['inputs'][2] = names['outputs'][4] = 'Synth'
        self.live.patchbay.rename(names)
        note = (0x90, 60, 9)
        self.assertEqual(self.after(plan(n1=[5], n3=[7]), (1, *note), (3, *note), (3, *note)), [(5, *note), (7, *note)])  # Its echo stops, once.
        self.after((1, *note))
        self.time += 1
        self.assertEqual(self.after((3, *note)), [(7, *note)])  # Played there.

    def test_no_hanging_notes(self):
        self.after(plan(n1=[2, 3], n4=[2]), (1, 0x93, 60, 9), (1, 0x93, 61, 9), (1, 0x83, 61, 0), (1, 0x93, 62, 9), (1, 0x93, 62, 0),
                   (1, 0xB3, 64, 127), (4, 0x93, 60, 9))
        self.assertEqual(self.after(plan(n1=[3], n4=[2])), [(2, 0xB3, 64, 0)])  # Input 4 still holds the note.
        self.assertEqual(self.after(plan(on=False, n1=[3], n4=[2])), [(3, 0x83, 60, 64), (3, 0xB3, 64, 0), (2, 0x83, 60, 64)])
        self.assertEqual(self.after(plan(on=False)), [])

    def test_panic(self):
        self.after(plan(n1=[2, 3]), (1, 0x90, 60, 9))
        self.sent.clear()
        self.live.take(('panic',))
        self.assertEqual(self.sent, [(2, 0x80, 60, 64), (3, 0x80, 60, 64)])
        self.assertEqual(self.after((1, 0x90, 61, 9)), [(2, 0x90, 61, 9), (3, 0x90, 61, 9)])

    def test_what_runs_is_stopped(self):
        both = plan(n1=[2, 3], n4=[2])
        self.after(both, (1, 0xFA))
        self.assertEqual(self.after(plan(n1=[2, 3], n4=[2], start=[3])), [(3, 0xFC)])
        self.assertEqual(self.after(plan(n1=[2, 3], n4=[2], clock=[2])), [(2, 0xFC)])
        self.after(both, (1, 0xFA), (1, 0xFC))
        self.assertEqual(self.after(plan(on=False)), [])

    def test_notes_that_were_on_when_the_device_went_away(self):
        self.after(plan(n1=[2]), (1, 0x90, 60, 9))
        outs = self.live.outs
        self.live.take(('outs', {}, threading.Event()))
        self.assertEqual(self.after((1, 0x90, 61, 9)), [])
        self.live.take(('outs', outs, threading.Event()))
        self.assertEqual(self.sent, [(2, 0x80, 60, 64), (2, 0x80, 61, 64)])

    def test_two_clocks_at_one_output_are_told(self):
        self.live.patchbay.set_live(plan(n1=[2, 3], n4=[2]))
        self.after((1, 0xF8), (4, 0xF8))
        self.assertEqual(self.live.snapshot()['double'], [2])
        self.live.patchbay.set_live(plan(n1=[2, 3], n4=[2], clock=[2]))
        self.assertEqual(self.live.snapshot()['double'], [])

    def test_kept_and_checked(self):
        bay = self.live.patchbay
        bay.rename(dict(patchbay.no_names(), inputs=['a'] * 8))
        bay.set_live(plan(n1=[3, 2]))
        self.assertEqual(self.bay(Device()).live, plan(n1=[2, 3]))
        for wrong in (None, {}, dict(no_live(), on=1), dict(no_live(), clock=[True]), dict(no_live(), routes=[[9]] * 8), dict(no_live(), more=1), dict(no_live(), channels=[[0]] * 8), dict(no_live(), channels=[[True]] * 8), dict(no_live(), channels=[[1]])):
            with self.assertRaises(ValueError):
                bay.set_live(wrong)
        data = json.loads(self.path.read_text())
        del data['live']['channels']  # As written by an earlier version, and by the one before that.
        self.path.write_text(json.dumps(data))
        self.assertEqual(self.bay(Device()).live, plan(n1=[2, 3]))
        del data['live']
        self.path.write_text(json.dumps(data))
        old = self.bay(Device())
        self.assertEqual((old.live, old.names['inputs'][0], old.error), (no_live(), 'a', None))


class LivePortTests(Base):
    def test_from_on_to_off(self):
        rtmidi = FakeRtmidi()
        patcher = patch.dict(sys.modules, rtmidi=rtmidi)
        patcher.start()
        self.addCleanup(patcher.stop)
        live = Live(Midi(), self.bay(Device()))
        live.start()

        def wait(true):
            until = time.monotonic() + 5
            while not true() and time.monotonic() < until:
                time.sleep(.01)
            self.assertTrue(true())

        def heard(message):
            next(port for port in list(rtmidi.clients) if getattr(port, 'call', None) and port.index == 1).call((message, 0), None)
        time.sleep(.05)
        self.assertEqual(rtmidi.clients, [])  # Off, it leaves MIDI alone.
        live.set(plan(n1=[2]))
        wait(lambda: live.ready)
        self.assertEqual(len(rtmidi.clients), 16)
        heard([0x90, 60, 9])
        wait(lambda: rtmidi.sent == [(2, (0x90, 60, 9))])
        rtmidi.names = NAMES[:1]  # Unplugged and back.
        live.wake.set()
        wait(lambda: not live.ready)
        rtmidi.names = list(NAMES)
        live.wake.set()
        live.wake.set()
        wait(lambda: live.ready)
        self.assertEqual(rtmidi.sent[1:], [(2, (0x80, 60, 64))])
        heard([0x90, 62, 9])
        live.stop()
        self.assertEqual(rtmidi.sent[2:], [(2, (0x90, 62, 9)), (2, (0x80, 62, 64))])
        self.assertEqual(rtmidi.clients, [])
        self.assertTrue(live.on)  # It is on again with the next start.


class PageTests(Base):
    def setUp(self):
        super().setUp()
        self.device = Device()
        self.patchbay = self.bay(self.device)
        self.server = patchbay.Server(('127.0.0.1', 0), patchbay.handler(self.patchbay, Lamps(self.device)))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, body=None, **headers):
        kind = {'Content-Type': 'application/json'} if body is not None else {}
        call = urllib.request.Request(f'http://127.0.0.1:{self.server.server_port}{path}',
                                      None if body is None else json.dumps(body).encode(), {**kind, **headers})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(call) as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, exc.read()

    def test_the_requests(self):
        self.assertIn(b'<!DOCTYPE html>', self.ask('/')[1])
        self.assertEqual(json.loads(self.ask('/state')[1])['routes'], None)
        self.assertEqual(self.ask('/write', dict(number=1, routes=STRAIGHT))[0], 409)  # Not read yet.
        self.patchbay.run()
        self.assertEqual(self.ask('/write', dict(routes=STRAIGHT))[0], 400)
        self.assertEqual(self.ask('/write', [])[0], 400)
        self.assertEqual(self.ask('/patchbay.py')[0], 404)
        self.assertEqual(self.ask('/logo/../patchbay.py')[0], 404)
        for name in patchbay.LOGOS:
            self.assertIn(b'<svg', self.ask(name)[1])
        self.assertEqual(self.ask('/names', patchbay.no_names())[0], 200)

    def test_live(self):
        self.assertEqual(self.ask('/live', no_live())[0], 404)  # Left out with --no-live.
        self.assertIsNone(json.loads(self.ask('/state')[1])['live'])
        live = Live(None, self.patchbay)
        self.server.RequestHandlerClass = patchbay.handler(self.patchbay, Lamps(self.device), live)
        self.assertEqual(self.ask('/live', plan(n1=[2]))[0], 200)
        self.assertEqual(self.ask('/live', {})[0], 400)
        self.assertEqual(json.loads(self.ask('/live')[1])['routes'][0], [2])
        self.assertEqual(self.ask('/panic', {})[0], 200)
        self.assertEqual(json.loads(self.ask('/state')[1])['live']['routes'][0], [2])

    def test_other_sites_are_refused(self):
        self.assertEqual(self.ask('/state', Host='evil.example')[0], 403)
        self.assertEqual(self.ask('/read', {}, Host='evil.example')[0], 403)
        self.assertEqual(self.ask('/read', {}, **{'Content-Type': 'text/plain'})[0], 403)
        self.assertEqual(self.device.sent, [])
        for host in ('localhost:8808', '192.168.1.5:8808', '[::1]:8808'):
            self.assertTrue(host_ok(host))
        self.assertFalse(host_ok(None))


if __name__ == '__main__':
    unittest.main()
