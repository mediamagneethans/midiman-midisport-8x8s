"""The MIDISPORT 8x8/s over USB without a driver, for a Mac. Offers what the class Midi of patchbay.py offers.

The device runs firmware of its own as soon as it is on, as USB product 1031 (seen with revision 0110). It talks in
packets of four bytes: up to three of MIDI, then the cable (high half) and how many of them count (low half).
Cables 0-7 are MIDI 1-8 and cable 8 is the control port.

Needs pyusb and libusb-package. Only one program at a time can use the device this way.
"""
import collections
import ctypes
import queue
import sys
import threading

VENDOR, PRODUCT = 0x0763, 0x1031
INPUT, OUTPUTS = 0x82, (0x02, 0x04)   # All inputs come in at one endpoint; even and odd cables go out at their own.
CONTROL = 8
AT_ONCE = 6        # The specification allows no more than two packets for a port in one transfer.
PATIENCE = 1       # Seconds that a message may wait for its turn.
LONGEST = 65536    # A longer SysEx is noise.
KEPT = 1000        # Messages that wait for a reader; older ones are lost.


def pack(cable, data):
    return b''.join(data[i:i + 3].ljust(3, b'\0') + bytes([cable << 4 | len(data[i:i + 3])]) for i in range(0, len(data), 3))


def unpack(raw):
    return [(raw[i + 3] >> 4, raw[i:i + (raw[i + 3] & 3)]) for i in range(0, len(raw) - 3, 4) if raw[i + 3] & 3]


def length(status):
    """How many data bytes belong to this status, or None for a SysEx."""
    if status < 0xF0:
        return 1 if status >> 4 in (0xC, 0xD) else 2
    return {0xF0: None, 0xF1: 1, 0xF2: 2, 0xF3: 1}.get(status, 0)


class Parser:
    """Whole messages out of the pieces of one cable. The device splits them anywhere and leaves out repeated status."""

    def __init__(self):
        self.status, self.data = None, []

    def feed(self, piece):
        done = []
        for byte in piece:
            if byte >= 0xF8:                    # Clock and the like may come in the middle of anything.
                done.append([byte])
            elif byte == 0xF7:
                if self.status == 0xF0:
                    done.append([0xF0, *self.data, 0xF7])
                self.status, self.data = None, []
            elif byte >= 0x80:
                self.status, self.data = byte, []
                if length(byte) == 0:
                    done.append([byte])
                    self.status = None
            elif self.status is not None:
                self.data.append(byte)
                if self.status == 0xF0:
                    if len(self.data) > LONGEST:
                        self.status, self.data = None, []
                elif len(self.data) == length(self.status):
                    done.append([self.status, *self.data])
                    self.data = []
                    if self.status >= 0xF0:     # Only messages with a channel may leave out their status.
                        self.status = None
        return done


def wanted(message, sysex, timing, active_sense):
    """The same choices as ignore_types() of python-rtmidi: True leaves that kind out."""
    status = message[0]
    return not (sysex and status == 0xF0 or timing and status in (0xF1, 0xF8, 0xF9) or active_sense and status == 0xFE)


class InPort:
    def __init__(self, link, cable, heard=None, **ignore):
        self.link, self.cable, self.heard, self.ignore = link, cable, heard, ignore
        self.kept = collections.deque(maxlen=KEPT)
        link.listeners.append(self)

    def take(self, message):
        if wanted(message, **self.ignore):
            if self.heard:
                self.heard(message)
            else:
                self.kept.append(message)

    def get_message(self):
        """As python-rtmidi: (message, time), or None. The time is not used here."""
        try:
            return self.kept.popleft(), 0
        except IndexError:
            if self.link.problem:
                raise RuntimeError('the MIDISPORT is gone') from None
            return None

    def close(self):
        if self in self.link.listeners:
            self.link.listeners.remove(self)


class OutPort:
    def __init__(self, link, cable):
        self.link, self.cable = link, cable

    def send_message(self, message):
        self.link.send(self.cable, bytes(message))

    def close(self):
        pass


class Pipes:
    """The transfers with the device, through the libusb of pyusb.

    pyusb itself does one transfer at a time and lets a thread wait for each, which made MIDI milliseconds later. Here
    several reads always wait at the device, and a write is handed over without waiting. One thread hears about both.
    """
    READS, WRITES, SIZE = 4, 16, 64
    BULK, INTERRUPT, COMPLETED = 2, 3, 0

    def __init__(self, device, backend=None, handle=None):
        import usb.backend.libusb1 as libusb1
        import usb.util
        if backend is None:
            usb.util.claim_interface(device, 0)
            backend, handle = device._ctx.backend, device._ctx.handle.handle   # Not public; the version is fixed.
        self.lib, self.context, self.handle = backend.lib, backend.ctx, handle
        self.lib.libusb_cancel_transfer.argtypes = [ctypes.POINTER(libusb1._libusb_transfer)]
        self.callback = libusb1._libusb_transfer_cb_fn_p(self.done)
        self.lock, self.problem, self.waiting, self.all = threading.RLock(), None, set(), {}
        self.free = queue.SimpleQueue()

    def make(self, endpoint, kind):
        transfer, buffer = self.lib.libusb_alloc_transfer(0), ctypes.create_string_buffer(self.SIZE)
        one = transfer.contents
        one.dev_handle, one.endpoint, one.type, one.length, one.timeout = self.handle, endpoint, kind, self.SIZE, 0
        one.buffer, one.callback = ctypes.cast(buffer, ctypes.c_void_p), self.callback
        self.all[ctypes.addressof(one)] = transfer, buffer
        return ctypes.addressof(one)

    def submit(self, key):
        """Hand it over; True when that worked."""
        with self.lock:
            if self.problem:
                return False
            self.waiting.add(key)
            code = self.lib.libusb_submit_transfer(self.all[key][0])
            if code:
                self.waiting.discard(key)
                self.problem = OSError(f'USB error {code}')
            return not code

    def start(self, heard, gone):
        """heard(bytes) for what comes in; gone(problem) once, when nothing is waiting any more."""
        self.heard, self.gone = heard, gone
        for _ in range(self.WRITES):
            self.free.put(self.make(0, self.BULK))
        for _ in range(self.READS):
            self.submit(self.make(INPUT, self.INTERRUPT))
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        hurry()
        cancelled = False
        while self.waiting:
            self.lib.libusb_handle_events(self.context)
            if self.problem and not cancelled:
                cancelled = True
                with self.lock:
                    for key in self.waiting:
                        self.lib.libusb_cancel_transfer(self.all[key][0])
        with self.lock:                    # With the problem known, write() touches no transfer any more.
            for transfer, _ in self.all.values():
                self.lib.libusb_free_transfer(transfer)
        self.gone(self.problem)

    def done(self, transfer):
        """Called by libusb, in the thread of run()."""
        one = transfer.contents
        key = ctypes.addressof(one)
        with self.lock:
            self.waiting.discard(key)
            if one.status != self.COMPLETED:
                self.problem = self.problem or OSError(f'USB transfer ended with status {one.status}')
        if one.endpoint & 0x80:
            raw = ctypes.string_at(one.buffer, one.actual_length)
            if self.submit(key):
                try:
                    self.heard(raw)
                except Exception as error:
                    self.problem = error
        else:
            self.free.put(key)

    def write(self, endpoint, raw):
        try:
            key = self.free.get(timeout=PATIENCE)
        except queue.Empty:
            raise RuntimeError('the MIDISPORT does not take any more MIDI') from None
        with self.lock:
            if not self.problem:
                transfer, buffer = self.all[key]
                ctypes.memmove(buffer, raw, len(raw))
                transfer.contents.endpoint, transfer.contents.length = endpoint, len(raw)
                if self.submit(key):
                    return
        self.free.put(key)
        raise RuntimeError('the MIDISPORT is gone')


def hurry():
    """Tells macOS that this thread may not wait for others."""
    if sys.platform == 'darwin':
        ctypes.CDLL(None).pthread_set_qos_class_self_np(0x21, 0)   # QOS_CLASS_USER_INTERACTIVE


class Link:
    """One connection with the device, from the moment it is found until it goes away."""

    def __init__(self, device, release, pipes):
        self.device, self.release = device, release
        self.listeners, self.problem = [], None
        self.sent = dict.fromkeys(range(9), 0)
        self.locks = threading.Lock(), threading.Lock()
        self.parsers = [Parser() for _ in range(16)]
        try:
            settings = device.get_active_configuration()
        except Exception:
            device.set_configuration()
            settings = device.get_active_configuration()
        if not {INPUT, *OUTPUTS} <= {point.bEndpointAddress for point in settings[(0, 0)]}:
            release(device)
            raise RuntimeError('the MIDISPORT looks different on USB than expected')
        self.pipes = pipes(device)
        self.pipes.start(self.hear, self.gone)

    def hear(self, raw):
        for cable, piece in unpack(raw):
            for message in self.parsers[cable].feed(piece):
                for port in tuple(self.listeners):
                    if port.cable == cable:
                        port.take(message)

    def gone(self, problem):
        self.problem = problem or OSError('gone')
        self.release(self.device)

    def send(self, cable, message):
        if self.problem:
            raise RuntimeError('the MIDISPORT is gone')
        with self.locks[cable % 2]:        # Nothing else in the middle of this message.
            for i in range(0, len(message), AT_ONCE):
                self.pipes.write(OUTPUTS[cable % 2], pack(cable, message[i:i + AT_ONCE]))
        self.sent[cable] += len(message)


def find_all():
    import libusb_package
    return list(libusb_package.find(find_all=True, idVendor=VENDOR, idProduct=PRODUCT))


def let_go(device):
    import usb.util
    usb.util.dispose_resources(device)


class UsbMidi:
    """The device as patchbay.py wants it."""

    hurry = staticmethod(hurry)

    def __init__(self, find=find_all, release=let_go, pipes=Pipes):
        self.find, self.release, self.pipes = find, release, pipes
        self.lock, self.link, self.times = threading.Lock(), None, 0

    def connected(self):
        """The connection, made when there is none yet; or None without a device."""
        with self.lock:
            if self.link and not self.link.problem:
                return self.link
            self.link, found = None, self.find()
            if len(found) > 1:
                raise RuntimeError('two of these devices are connected; connect only one')
            if found:
                self.link = Link(found[0], self.release, self.pipes)
                self.times += 1
            return self.link

    def devices(self):
        """Changes when the device comes or goes."""
        return [self.times] if self.connected() else []

    def names(self):
        return [f'MIDISPORT 8x8/s {name}' for name in (*(f'MIDI {n}' for n in range(1, 9)), 'Control')] if self.connected() else []

    def present(self):
        return self.connected() is not None

    def _needed(self):
        link = self.connected()
        if link is None:
            raise RuntimeError('the MIDISPORT was not found')
        return link

    def open_control(self):
        link = self._needed()
        return InPort(link, CONTROL, sysex=False, timing=True, active_sense=True), OutPort(link, CONTROL)

    def open_inputs(self):
        link = self._needed()
        return {n: InPort(link, n - 1, sysex=True, timing=True, active_sense=True) for n in range(1, 9)}

    def open_live(self, heard):
        link = self._needed()
        outs = {n: OutPort(link, n - 1) for n in range(1, 9)}
        ins = {n: InPort(link, n - 1, lambda message, n=n: heard(n, message), sysex=False, timing=False, active_sense=True)
               for n in range(1, 9)}
        return ins, outs

    def close_live(self, ins, outs):
        for port in (*ins.values(), *outs.values()):
            port.close()

    @staticmethod
    def close(port):
        port.close()

    def sent(self):
        """Output number -> bytes sent to it. Nothing else can use the device meanwhile, so this is all there is."""
        link = self.link
        return {} if link is None else {n: link.sent[n - 1] for n in range(1, 9)}
