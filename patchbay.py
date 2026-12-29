#!/usr/bin/env python3
"""Patchbay editor for the Midiman/M-Audio MIDISPORT 8x8/s, as a page in your browser.

The device keeps eight programs: which inputs go to which outputs when it works without a computer.
This reads them and writes one at a time, only when you press the button, and reads it back.
With USB routing on (Live in the code), this computer passes MIDI from the inputs to the outputs itself, with a filter per output.

    python3 patchbay.py            then open http://localhost:8808

Message format: https://alsa.opensrc.org/USBMidiDevices and
https://github.com/bharatrajagopalan/midisport-patchbay-editor
"""
import argparse
import errno
import ipaddress
import json
import os
import queue
import re
import signal
import socket
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

NUMBERS = range(1, 9)
HEAD = (0xF0, 0x00, 0x01, 0x05, 0x7F, 0x00, 0x00, 0x04, 0x00)
PATCH, REQUEST = 0x01, 0x41
SETTINGS, SETTINGS_REQUEST = 0x02, 0x42
# In the settings, found out with a real device: byte 14 is the frame rate, byte 25 the program chosen with Reset.
FORMATS = ('24', '25', '30D', '30', '29.97')
LENGTH = 28       # A program: head, PATCH, its number, two bytes per input, F7.
ANSWER = 1.5      # Seconds to wait for one program.
QUICK = .4        # And for the settings, while the lamps wait.
STORE = .3        # Seconds that the device gets to keep a program, before each look.
LOOKS = 3
WATCHED = 6.0     # Seconds that the lamps stay alive after the last request of a page.
LIT = 1.0
NAME_LENGTH = 24
MAX_BODY = 65536
PAGE = Path(__file__).with_name('patchbay.html')
LOGOS = {f'/logo/{name}.svg': PAGE.with_name('logo') / f'{name}.svg' for name in ('midisport', 'midiman')}


# The messages.

def request(number):
    return (*HEAD, REQUEST, number, 0xF7)


def check_routes(routes):
    if type(routes) is not list or len(routes) != 8 or any(
            type(outs) is not list or any(type(out) is not int or out not in NUMBERS for out in outs) for outs in routes):
        raise ValueError('Not a valid set of connections')


def encode(number, routes):
    """The message with this program: the device answers with it, and keeps it when it gets it."""
    if type(number) is not int or number not in NUMBERS:
        raise ValueError('Not a program number')
    check_routes(routes)
    masks = [sum(1 << out - 1 for out in set(outs)) for outs in routes]
    return (*HEAD, PATCH, number, *(half for mask in masks for half in (mask & 15, mask >> 4)), 0xF7)


def decode(raw, number=None):
    """Per input the outputs it goes to, or None for any other message. Outputs 1-4 come first, lowest bit first."""
    raw = tuple(raw)
    if (len(raw) != LENGTH or raw[:4] != HEAD[:4] or raw[9] != PATCH or raw[-1] != 0xF7
            or number not in (None, raw[10]) or any(value > 15 for value in raw[11:-1])):
        return None
    return [[bit + 1 for bit in range(8) if (raw[11 + 2 * i] | raw[12 + 2 * i] << 4) >> bit & 1] for i in range(8)]


def decode_settings(raw):
    """The Format lamp that is on and the program in use, or None for any other message."""
    raw = tuple(raw)
    if len(raw) != 27 or raw[:4] != HEAD[:4] or raw[9] != SETTINGS or raw[-1] != 0xF7:
        return None
    return dict(format=FORMATS[raw[14]] if raw[14] < len(FORMATS) else None, program=raw[25] if raw[25] in NUMBERS else None)


# The ports.

def find(names, pattern):
    """The only port with this name, or None. With two of these devices nothing is chosen for you."""
    found = [name for name in names if re.search(pattern, name, re.IGNORECASE)]
    return found[0] if len(found) == 1 else None


def input_pattern(number):
    return rf'^midisport 8x8.*\bmidi {number}(?: \d+:\d+)?$'


CARDS = Path('/proc/asound')
LINUX = sys.platform == 'linux'


def cards_of_the_device(cards):
    """The folders in which Linux tells about it, with the place on USB, which is new each time it is connected."""
    found = []
    for card in sorted(cards.glob('card[0-9]*')):
        try:
            if (card / 'usbid').read_text().strip() in ('0763:1033', '0763:1031'):
                found.append((card, (card / 'usbbus').read_text().strip()))
        except OSError:
            continue
    return found


class Midi:
    """The device through python-rtmidi."""

    def __init__(self, control=None):
        self.control = re.escape(control) if control else r'^midisport 8x8.* control'

    @staticmethod
    def close(port):
        # Without delete() the ALSA client stays until the garbage collector comes; there are only 64.
        port.close_port()
        if hasattr(port, 'delete'):
            port.delete()

    def devices(self):
        """Changes when the device comes or goes.

        On Linux from its files: python-rtmidi lets nothing else run while it looks up the names, often for
        many milliseconds, and MIDI would wait for that.
        """
        if LINUX:
            return cards_of_the_device(CARDS)
        return [name for name in self.names() if 'midisport' in name.lower()]

    def names(self):
        import rtmidi
        probe = rtmidi.MidiIn()
        try:
            return probe.get_ports()
        finally:
            self.close(probe)

    def present(self):
        return find(self.names(), self.control) is not None

    def _open(self, port, name, **ignore):
        try:
            if ignore:
                port.ignore_types(**ignore)
            port.open_port(port.get_ports().index(name))
        except Exception:
            self.close(port)
            raise
        return port

    def open_control(self):
        import rtmidi
        target = rtmidi.MidiOut()
        name = find(target.get_ports(), self.control)
        source = find(self.names(), self.control)
        if name is None or source is None:
            self.close(target)
            raise RuntimeError('the control port of the MIDISPORT was not found')
        self._open(target, name)
        try:
            return self._open(rtmidi.MidiIn(), source, sysex=False, timing=True, active_sense=True), target
        except Exception:
            self.close(target)
            raise

    def open_inputs(self):
        """Input number -> port. Clock and active sensing are left out: some synths never stop sending them."""
        import rtmidi
        names, ports = self.names(), {}
        try:
            for number in NUMBERS:
                name = find(names, input_pattern(number))
                if name:
                    ports[number] = self._open(rtmidi.MidiIn(), name, sysex=True, timing=True, active_sense=True)
        except Exception:
            for port in ports.values():
                self.close(port)
            raise
        return ports

    def open_live(self, heard):
        """Inputs and outputs, number -> port. heard(number, message) comes from another thread, clock included."""
        import rtmidi
        names, ins, outs = self.names(), {}, {}
        try:
            for number in NUMBERS:
                target = rtmidi.MidiOut()
                name = find(target.get_ports(), input_pattern(number))
                if name:
                    outs[number] = self._open(target, name)
                else:
                    self.close(target)
            for number in NUMBERS:
                name = find(names, input_pattern(number))
                if name:
                    port = rtmidi.MidiIn()
                    port.set_callback(lambda event, _, number=number: heard(number, event[0]))
                    ins[number] = self._open(port, name, sysex=False, timing=False, active_sense=True)
        except Exception:
            self.close_live(ins, outs)
            raise
        return ins, outs

    def close_live(self, ins, outs):
        # python-rtmidi waits for its own thread while closing, and that thread may be waiting for us:
        # first let no new message in, then give the last one time to finish.
        for port in ins.values():
            port.cancel_callback()
        if ins:
            time.sleep(.05)
        for port in (*ins.values(), *outs.values()):
            self.close(port)


def system_midi(control=None):
    """The way to the device on this computer, or the reason why there is none."""
    if sys.platform == 'darwin':
        try:
            import libusb_package  # noqa: F401
            import usb.core  # noqa: F401
        except ImportError:
            raise SystemExit('The USB library is missing. Install with mac/install.sh') from None
        from usbmidi import UsbMidi
        return UsbMidi()
    try:
        import rtmidi  # noqa: F401
    except ImportError:
        raise SystemExit('python-rtmidi is missing. Debian and Raspberry Pi OS: sudo apt install python3-rtmidi') from None
    return Midi(control)


def sent_bytes(cards=CARDS):
    """Output number -> bytes that any program on this computer has sent to it, or {} when that is not known.

    Linux counts them itself, so nothing has to be opened for this. The count cannot tell clock from notes.
    """
    found = []
    for card, _ in cards_of_the_device(cards):
        try:
            found.append((card / 'midi0').read_text())
        except OSError:
            continue
    if len(found) != 1:
        return {}
    counts = {int(number) + 1: int(count) for number, count in re.findall(r'^Output (\d+)\n\s*Tx bytes\s*: (\d+)', found[0], re.MULTILINE)}
    return {number: counts[number] for number in NUMBERS if number in counts}


# What is kept.

def no_names():
    return dict(inputs=[''] * 8, outputs=[''] * 8)


CHANNELS = list(range(1, 17))


def no_live():
    return dict(on=False, routes=[[] for _ in NUMBERS], clock=[True] * 8, start=[True] * 8, program=[True] * 8, channels=[CHANNELS] * 8)


def check_live(live):
    if type(live) is dict:  # Earlier versions had no channels and no program changes.
        live = {'channels': no_live()['channels'], 'program': no_live()['program'], **live}
    if type(live) is not dict or set(live) != set(no_live()) or type(live['on']) is not bool or any(
            type(live[key]) is not list or len(live[key]) != 8 or any(type(one) is not bool for one in live[key]) for key in ('clock', 'start', 'program')) or (
            type(live['channels']) is not list or len(live['channels']) != 8 or any(
                type(row) is not list or any(type(one) is not int or one not in CHANNELS for one in row) for row in live['channels'])):
        raise ValueError('Not a valid setting for USB routing')
    check_routes(live['routes'])
    return dict(live, routes=[sorted(set(outs)) for outs in live['routes']], channels=[sorted(set(row)) for row in live['channels']])


class Patchbay:
    def __init__(self, midi, path, now=time.monotonic, sleep=time.sleep):
        self.midi, self.path, self.now, self.sleep = midi, Path(path), now, sleep
        self.lock = threading.Lock()
        self.line = threading.Lock()  # One question to the device at a time.
        self.settings = None
        self.quiet = False      # Ask for the settings only after reading, not all the time.
        self.busy = None        # 'read' or 'write'.
        self.error = self.written = None
        self.locked = False     # The file could not be read: do not write over it.
        self.last = None        # dict(at, programs: eight messages as hex)
        self.names, self.live = no_names(), no_live()
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            self.names = self._check_names(data['names'])
            last = data['last']
            if last is not None and (type(last['at']) is not str or len(last['programs']) != 8
                                     or any(decode(bytes.fromhex(one), n) is None for n, one in enumerate(last['programs'], 1))):
                raise ValueError('incomplete')
            self.live = check_live(data.get('live', no_live()))
            self.last = last
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.locked, self.names = True, no_names()
            self.error = f'{self.path} cannot be read ({exc}). Move it away to start again'

    def _keep(self, **changes):
        """Call with the lock. First the file, then the memory."""
        if self.locked:
            raise RuntimeError(f'{self.path} cannot be read; nothing is written over it')
        data = dict(last=self.last, names=self.names, live=self.live)
        data.update(changes)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        temp.replace(self.path)
        self.last, self.names, self.live = data['last'], data['names'], data['live']

    @staticmethod
    def _check_names(names):
        if type(names) is not dict or set(names) != {'inputs', 'outputs'} or any(
                type(row) is not list or len(row) != 8 or any(type(name) is not str or len(name) > NAME_LENGTH for name in row)
                for row in names.values()):
            raise ValueError(f'Eight names each, of at most {NAME_LENGTH} characters')
        return {key: [name.strip() for name in row] for key, row in names.items()}

    def rename(self, names):
        names = self._check_names(names)
        with self.lock:
            self._keep(names=names)

    def set_live(self, live):
        live = check_live(live)
        with self.lock:
            self._keep(live=live)

    def start(self, number=None, routes=None):
        """Reads all programs, or writes this one."""
        message = None if number is None and routes is None else encode(number, routes)
        with self.lock:
            if self.busy:
                raise RuntimeError('The MIDISPORT is still busy')
            if self.locked:
                raise RuntimeError(self.error)
            if message and self.last is None:
                raise RuntimeError('Read the device first')
            self.busy, self.error, self.written = 'write' if message else 'read', None, None
        threading.Thread(target=self.run, args=(message,), daemon=True).start()

    def run(self, message=None):
        try:
            with self.line:
                self.write(message) if message else self.read()
            if self.quiet and not message:
                self.look()
        except Exception as exc:
            self.error = ('Not written: ' if message else 'Not read: ') + str(exc)
            print(self.error, flush=True)
        finally:
            self.busy = None

    def read(self):
        """Asks for each program; sends nothing that changes the device."""
        inp, out = self.midi.open_control()
        try:
            programs = [self._ask(inp, out, number) for number in NUMBERS]
        finally:
            self.midi.close(inp)
            self.midi.close(out)
        new = dict(at=time.strftime('%Y-%m-%d %H:%M'), programs=programs)
        with self.lock:
            self._keep(last=new)

    def write(self, message):
        """Only this program. What is kept afterwards is what the device says, not what was sent."""
        number, wanted = message[10], bytes(message).hex()
        inp, out = self.midi.open_control()
        try:
            self._ask(inp, out, number)  # Send nothing to a device that does not answer.
            out.send_message(list(message))
            for _ in range(LOOKS):
                self.sleep(STORE)
                found = self._ask(inp, out, number)
                if found == wanted:
                    break
        finally:
            self.midi.close(inp)
            self.midi.close(out)
        with self.lock:
            programs = list(self.last['programs'])
            programs[number - 1] = found
            self._keep(last=dict(self.last, programs=programs))
        if found != wanted:
            raise RuntimeError(f'the device holds something else in program {number} than was sent')
        self.written = number

    def look(self):
        """The settings of the device, or None when it does not say. Asks nothing while it reads or writes."""
        if self.line.acquire(blocking=False):
            try:
                self.settings = self._ask_settings()
            except Exception:
                self.settings = None
            finally:
                self.line.release()
        return self.settings

    def _ask_settings(self):
        inp, out = self.midi.open_control()
        try:
            out.send_message([*HEAD, SETTINGS_REQUEST, 0xF7])
            until = self.now() + QUICK
            while self.now() < until:
                event = inp.get_message()
                if event is None:
                    self.sleep(.01)
                elif decode_settings(event[0]):
                    return decode_settings(event[0])
        finally:
            self.midi.close(inp)
            self.midi.close(out)

    def _ask(self, inp, out, number):
        while inp.get_message():
            pass
        out.send_message(list(request(number)))
        until, other = self.now() + ANSWER, None
        while self.now() < until:
            event = inp.get_message()
            if event is None:
                self.sleep(.01)
            elif decode(event[0], number) is not None:
                return bytes(event[0]).hex()
            elif event[0][0] == 0xF0:  # The control port also gives timecode.
                other = bytes(event[0]).hex(' ')
        raise RuntimeError(f'unknown answer for program {number}: {other}' if other else f'no answer for program {number}')

    def snapshot(self):
        last = self.last
        return dict(busy=self.busy, error=self.error, written=self.written, at=last and last['at'],
                    routes=last and [decode(bytes.fromhex(one)) for one in last['programs']], names=self.names, name_length=NAME_LENGTH)


CLOCK = (0xF8, 0xF9)                     # The tempo.
TRANSPORT = (0xFA, 0xFB, 0xFC, 0xF2)     # Start, Continue, Stop and the place in the song.
STOP = [0xFC]
PROGRAM = 0xC0                           # Program change: another sound.
PEDAL = 64
ECHO = .1  # Seconds. What an instrument sends back by then is what it got ("soft thru").


class Live:
    """Passes MIDI from the inputs to the outputs while it is on. Off, it opens nothing.

    One thread sends everything, in the order in which it came in. Another one looks for the device.
    """

    def __init__(self, midi, patchbay, now=time.monotonic, clock=True):
        self.midi, self.patchbay, self.now = midi, patchbay, now
        self.clock = clock      # Without it another program sends clock and Start/stop, and follows our switches.
        self.passed = {}        # (output, message) -> when, for the outputs whose instrument is on an input too.
        self.queue, self.wake, self.stopping = queue.SimpleQueue(), threading.Event(), False
        self.plan, self.outs = no_live(), {}
        self.notes, self.pedals, self.running = {}, {}, set()  # What is on, per (input, output).
        self.clocks, self.heard = {}, {}  # Input -> when its last clock came in, and its last other message.
        self.went = {}  # Output -> when it last got something else than clock.
        self.ready, self.error, self.threads = False, None, []

    @property
    def on(self):
        return self.patchbay.live['on']

    def set(self, plan):
        if type(plan) is dict and 'program' not in plan:  # From a program that does not know this switch: leave it.
            plan = dict(plan, program=self.patchbay.live['program'])
        self.patchbay.set_live(plan)
        self.changed()

    def changed(self):
        self.queue.put(('plan', self.patchbay.live))
        self.wake.set()

    def panic(self):
        """Ends all notes that went through here; Live stays on."""
        self.queue.put(('panic',))

    def start(self):
        sys.setswitchinterval(.001)  # The page may not hold up MIDI for long.
        self.threads = [threading.Thread(target=run, daemon=True) for run in (self.send_all, self.watch)]
        for thread in self.threads:
            thread.start()
        self.changed()

    def stop(self):
        """Ends the notes that are on. What is kept stays as it is."""
        self.queue.put(('plan', no_live()))
        self.stopping = True
        self.wake.set()
        for thread in reversed(self.threads):
            thread.join(3)

    def snapshot(self):
        plan, now = self.patchbay.live, self.now()
        ticking = [number for number, at in list(self.clocks.items()) if now - at < 1]
        double = [out for out in NUMBERS if plan['clock'][out - 1] and sum(out in plan['routes'][number - 1] for number in ticking) > 1]
        return dict(plan, ready=self.ready, error=self.error, double=double if plan['on'] and self.clock else [], clock_elsewhere=not self.clock)

    # The thread that looks for the device.

    def watch(self):
        ins, outs, there = {}, {}, None
        while True:
            try:
                wanted = self.on and not self.stopping
                found = self.midi.devices() if wanted else None
                if found != there or found and not self.ready:  # The ports come a little later than the device.
                    self.swap({})
                    self.midi.close_live(ins, outs)
                    ins, outs, there = {}, {}, found
                    if found:
                        ins, outs = self.midi.open_live(lambda number, message: self.queue.put(('midi', number, message)))
                        self.swap(outs)
                    self.ready, self.error = len(ins) == len(outs) == 8, None
            except Exception as exc:
                self.swap({})
                self.midi.close_live(ins, outs)
                ins, outs, there, self.ready = {}, {}, None, False
                if self.error != str(exc):
                    self.error = str(exc)
                    print('USB routing:', exc, flush=True)
            if self.stopping and not ins and not outs:
                self.queue.put(None)
                return
            self.wake.wait(2)
            self.wake.clear()

    def swap(self, outs):
        """Other outputs, and only back when the sending thread has let go of the old ones."""
        done = threading.Event()
        self.queue.put(('outs', outs, done))
        done.wait(3)

    # The thread that sends.

    def send_all(self):
        getattr(self.midi, 'hurry', lambda: None)()
        while (item := self.queue.get()) is not None:
            self.take(item)

    def take(self, item):
        if item[0] == 'midi':
            self.forward(*item[1:])
        elif item[0] == 'plan':
            self.change(item[1])
        elif item[0] == 'panic':
            for pair in sorted({*self.notes, *self.pedals, *self.running}):
                self.release(pair)
        else:
            self.outs = item[1]
            if self.outs:  # What was on when the device went away.
                for pair in {*self.notes, *self.pedals, *self.running}:
                    self.release(pair)
            item[2].set()

    def send(self, out, message):
        port = self.outs.get(out)
        if port is not None:
            try:
                port.send_message(message)
                if message[0] not in CLOCK:
                    self.went[out] = self.now()
            except Exception as exc:
                self.error = f'output {out}: {exc}'

    def forward(self, number, message):
        status, plan = message[0], self.plan
        if status in CLOCK:
            self.clocks[number] = self.now()
        else:
            self.heard[number] = self.now()
        if not plan['on']:
            return
        if status < 0xF0 and self.echo(number, message):
            return
        for out in plan['routes'][number - 1]:
            if self.passes(plan, out, status):
                self.send(out, message)
                self.remember((number, out), message)

    def echo(self, number, message):
        """With the same name at an input and an output, it is one instrument. What it sends back at once would go round for ever."""
        names, now, key = self.patchbay.names, self.now(), tuple(message)
        name = names['inputs'][number - 1]
        if name and any(self.passed.pop((out, key), -ECHO) > now - ECHO for out in NUMBERS if names['outputs'][out - 1] == name):
            return True
        for out in self.plan['routes'][number - 1]:
            if names['outputs'][out - 1] and names['outputs'][out - 1] in names['inputs']:
                self.passed[out, key] = now
        if len(self.passed) > 256:
            self.passed = {key: at for key, at in self.passed.items() if now - at < ECHO}
        return False

    def passes(self, plan, out, status):
        if not self.clock and status in (*CLOCK, *TRANSPORT):
            return False
        if status in CLOCK:
            return plan['clock'][out - 1]
        if status in TRANSPORT:
            return plan['clock'][out - 1] and plan['start'][out - 1]
        if status & 0xF0 == PROGRAM and not plan['program'][out - 1]:
            return False
        return status >= 0xF0 or (status & 0x0F) + 1 in plan['channels'][out - 1]

    def remember(self, pair, message):
        status, kind, channel = message[0], message[0] & 0xF0, message[0] & 0x0F
        if status in (0xFA, 0xFB):
            self.running.add(pair)
        elif status == 0xFC:
            self.running.discard(pair)
        elif kind in (0x80, 0x90):
            notes = self.notes.setdefault(pair, set())
            (notes.add if kind == 0x90 and message[2] else notes.discard)((channel, message[1]))
        elif kind == 0xB0 and message[1] == PEDAL:
            pedals = self.pedals.setdefault(pair, set())
            (pedals.add if message[2] >= 64 else pedals.discard)(channel)
        elif kind == 0xB0 and message[1] in (120, 123):
            self.notes[pair] = {note for note in self.notes.get(pair, ()) if note[0] != channel}

    @staticmethod
    def others(kept, pair):
        """What other inputs still hold at the same output."""
        return set().union(*(on for other, on in kept.items() if other != pair and other[1] == pair[1]))

    def release(self, pair):
        self.end_notes(pair)
        self.halt(pair)

    def end_notes(self, pair, channels=()):
        """Ends what is on, except on these channels."""
        out = pair[1]
        notes = {note for note in self.notes.get(pair, ()) if note[0] + 1 not in channels}
        pedals = {channel for channel in self.pedals.get(pair, ()) if channel + 1 not in channels}
        for channel, note in sorted(notes - self.others(self.notes, pair)):
            self.send(out, [0x80 | channel, note, 64])
        for channel in sorted(pedals - self.others(self.pedals, pair)):
            self.send(out, [0xB0 | channel, PEDAL, 0])
        self.notes[pair] = self.notes.get(pair, set()) - notes
        self.pedals[pair] = self.pedals.get(pair, set()) - pedals

    def halt(self, pair):
        """An output that gets no Stop any more would play on for ever."""
        if pair in self.running:
            self.running.discard(pair)
            if not any(other[1] == pair[1] for other in self.running):
                self.send(pair[1], STOP)

    def change(self, plan):
        def pairs(one):
            return {(number, out) for number in NUMBERS for out in one['routes'][number - 1]} if one['on'] else set()
        old, self.plan = self.plan, plan
        for pair in sorted(pairs(old) - pairs(plan)):
            self.release(pair)
        for pair in sorted({*self.notes, *self.pedals}):
            self.end_notes(pair, plan['channels'][pair[1] - 1])
        for pair in sorted(self.running):
            if not self.passes(plan, pair[1], STOP[0]):
                self.halt(pair)


class Lamps:
    """Which ports receive or send something, only while a page is open. Also knows whether the device is there."""

    def __init__(self, midi, now=time.monotonic, sent=sent_bytes, look=lambda: None, live=None):
        self.midi, self.now, self.sent, self.look, self.live = midi, now, sent, look, live
        self.settings = None
        self.watched, self.heard, self.present, self.error = None, {}, False, None
        self.counts, self.went = {}, {}
        self.wake = threading.Event()

    def watch(self):
        self.watched = self.now()
        self.wake.set()

    def _lit(self, times):
        now = self.now()
        return [number in times and now - times[number] < LIT for number in NUMBERS]

    def lit(self):
        return self._lit({**self.heard, **self.live.heard} if self.live and self.live.on else self.heard)

    def lit_out(self):
        return self._lit(self.went) if self.counts else None

    def _count(self):
        counts = self.sent()
        for number, count in counts.items():
            if self.counts.get(number, count) != count:
                self.went[number] = self.now()
        self.counts = counts

    def _close(self, ports):
        for port in ports.values():
            self.midi.close(port)

    def run(self, stop):
        ports, before, look = {}, None, 0
        while not stop.is_set():
            try:
                wanted = self.watched is not None and self.now() - self.watched < WATCHED
                if not wanted or self.now() >= look:
                    look = self.now() + 2
                    # Live hears the inputs already: open nothing twice, and look up no names while it plays.
                    alone = not (self.live and self.live.on)
                    found = (self.midi.devices(), alone) if wanted else None
                    changed = found != before
                    if changed:
                        self._close(ports)
                        ports, before = {}, found
                        if found and found[0] and alone:
                            ports = self.midi.open_inputs()
                    if wanted:
                        if changed or not self.present:
                            self.present = bool(found[0]) and self.midi.present()
                        self.error = None
                        self.settings = self.look() if self.present else None
                if wanted:
                    self._count()
                else:
                    self.counts = {}
                for number, port in ports.items():
                    while port.get_message() is not None:
                        self.heard[number] = self.now()
            except Exception as exc:
                self._close(ports)
                ports, before, self.present = {}, None, False
                if self.error != str(exc):
                    self.error = str(exc)
                    print('MIDI:', exc, flush=True)
            self.wake.wait(.1 if ports or before and before[0] else 1)
            self.wake.clear()
        self._close(ports)


# The page.

def host_ok(host):
    """Only our own name or an address: a page elsewhere cannot point its own name at this one."""
    name = re.sub(r':\d+$', '', host or '').strip('[]').lower().rstrip('.')
    own = socket.gethostname().lower().split('.')[0]
    if name in ('localhost', own, own + '.local'):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def handler(patchbay, lamps, live=None):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, body, kind='application/json'):
            body = body if type(body) is bytes else json.dumps(body).encode()
            self.send_response(status)
            for key, value in (('Content-Type', kind + '; charset=utf-8'), ('Content-Length', len(body)), ('Cache-Control', 'no-store'),
                               ('X-Frame-Options', 'DENY'), ('X-Content-Type-Options', 'nosniff')):
                self.send_header(key, str(value))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not host_ok(self.headers.get('Host')):
                self.reply(403, dict(error='Unknown host name'))
            elif self.path == '/':
                self.reply(200, PAGE.read_bytes(), 'text/html')
            elif self.path in LOGOS:
                self.reply(200, LOGOS[self.path].read_bytes(), 'image/svg+xml')
            elif self.path == '/live' and live:  # For another program on this computer. Opens nothing.
                self.reply(200, dict(live.snapshot(), names=patchbay.names, went=lamps._lit(live.went)))
            elif self.path == '/state':
                lamps.watch()
                data = patchbay.snapshot()
                self.reply(200, dict(data, present=lamps.present, lit=lamps.lit(), lit_out=lamps.lit_out(), settings=lamps.settings if lamps.present else None, error=data['error'] or lamps.error, live=live and live.snapshot()))
            else:
                self.reply(404, dict(error='Not found'))

        def do_POST(self):
            # The JSON type cannot be sent from another site without asking first, which is refused.
            if not host_ok(self.headers.get('Host')) or self.headers.get_content_type() != 'application/json':
                return self.reply(403, dict(error='Refused'))
            try:
                length = int(self.headers.get('Content-Length') or 0)
                if not 0 < length <= MAX_BODY:
                    raise ValueError('Too long')
                command = json.loads(self.rfile.read(length))
                if type(command) is not dict:
                    raise ValueError('Unknown command')
                if self.path == '/read':
                    patchbay.start()
                elif self.path == '/write':
                    if command.get('number') is None:
                        raise ValueError('Not a program number')
                    patchbay.start(command['number'], command.get('routes'))
                elif self.path == '/names':
                    patchbay.rename(command)
                elif self.path == '/live' and live:
                    live.set(command)
                elif self.path == '/panic' and live:
                    live.panic()
                else:
                    return self.reply(404, dict(error='Not found'))
                self.reply(200, dict(ok=True))
            except ValueError as exc:
                self.reply(400, dict(error=str(exc)))
            except (OSError, RuntimeError) as exc:
                self.reply(409, dict(error=str(exc)))

        def log_message(self, *args):
            pass

    return Handler


def leave():
    """On a Mac the USB library still waits for MIDI, and could hold up a normal end of the program."""
    if sys.platform == 'darwin':
        sys.stdout.flush()
        os._exit(0)


FILE = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'midisport-8x8s' / 'patchbay.json'


class Server(ThreadingHTTPServer):
    def server_bind(self):
        """Without the usual search for our own name on the network: slow on a Mac, which also asks permission for it."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Editor:
    """Everything together: the device, what is kept, the lamps, Live and the page."""

    def __init__(self, midi, file=FILE, address='127.0.0.1', port=0, live=True, clock=True):
        self.patchbay = patchbay = Patchbay(midi, file)
        self.live = live = Live(midi, patchbay, clock=clock) if live else None
        patchbay.quiet = not clock  # Perhaps the song of that other program plays.
        # Asking for the settings opens ports each time, which could hold up the clock.
        self.lamps = Lamps(midi, sent=getattr(midi, 'sent', sent_bytes), live=live,
                           look=lambda: patchbay.settings if live and (live.on or not clock) else patchbay.look())
        self.server = Server((address, port), handler(patchbay, self.lamps, live))
        self.port = self.server.server_address[1]
        self.stopping, self.thread = threading.Event(), None

    def start(self):
        self.thread = threading.Thread(target=self.lamps.run, args=(self.stopping,), daemon=True)
        self.thread.start()
        if self.live:
            self.live.start()

    def stop(self):
        self.stopping.set()
        self.lamps.wake.set()
        self.thread.join(3)
        if self.live:
            self.live.stop()


def main():
    parser = argparse.ArgumentParser(description='Patchbay editor for the MIDISPORT 8x8/s, as a page in your browser.')
    parser.add_argument('--port', type=int, default=8808)
    parser.add_argument('--listen', default='127.0.0.1', metavar='ADDRESS',
                        help='0.0.0.0 makes the page available to everyone on your network; there is no password')
    parser.add_argument('--control', metavar='NAME', help='part of the name of the control port, if it is not found by itself')
    parser.add_argument('--file', type=Path, default=FILE, help='where the programs and names are kept')
    parser.add_argument('--no-live', action='store_true',
                        help='leave out USB mode, for a computer where another program already passes MIDI on')
    parser.add_argument('--clock-elsewhere', action='store_true',
                        help='USB routing leaves clock and start/stop to another program on this computer, which reads the switches at /live')
    parser.add_argument('--ports', action='store_true', help='show the MIDI inputs of this computer and stop')
    args = parser.parse_args()
    midi = system_midi(args.control)
    if args.ports:
        print('\n'.join(midi.names()) or 'No MIDI inputs')
        return leave()
    try:
        editor = Editor(midi, args.file, args.listen, args.port, not args.no_live, not args.clock_elsewhere)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        raise SystemExit(f'Port {args.port} is in use. The editor probably runs already: open http://localhost:{args.port}/')
    editor.start()
    print(f'Open http://{"localhost" if args.listen == "127.0.0.1" else socket.gethostname() + ".local"}:{args.port}/   (Ctrl+C stops)', flush=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())   # Also then end the notes that are on.
    try:
        editor.server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        editor.stop()
        leave()


if __name__ == '__main__':
    main()
