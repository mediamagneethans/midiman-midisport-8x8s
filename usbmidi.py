"""The MIDISPORT 8x8/s over USB without a driver, for a Mac. Offers what the class Midi of patchbay.py offers.

The device runs firmware of its own as soon as it is on, as USB product 1031 (seen with revision 0110). It talks in
packets of four bytes: up to three of MIDI, then the cable (high half) and how many of them count (low half).
Cables 0-7 are MIDI 1-8 and cable 8 is the control port.

Needs pyusb and libusb-package. Only one program at a time can use the device this way.
"""
import collections
import threading

VENDOR, PRODUCT = 0x0763, 0x1031
INPUT, OUTPUTS = 0x82, (0x02, 0x04)   # All inputs come in at one endpoint; even and odd cables go out at their own.
CONTROL = 8
AT_ONCE = 6        # The specification allows no more than two packets for a port in one transfer.
PATIENCE = 1000    # Milliseconds that the device may take for one transfer.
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


class Link:
    """One connection with the device, from the moment it is found until it goes away."""

    def __init__(self, device, release):
        self.device, self.release = device, release
        self.listeners, self.problem = [], None
        self.sent = dict.fromkeys(range(9), 0)
        self.locks = threading.Lock(), threading.Lock()
        try:
            settings = device.get_active_configuration()
        except Exception:
            device.set_configuration()
            settings = device.get_active_configuration()
        if not {INPUT, *OUTPUTS} <= {point.bEndpointAddress for point in settings[(0, 0)]}:
            release(device)
            raise RuntimeError('the MIDISPORT looks different on USB than expected')
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        """The only reader. It never gives up halfway: on a Mac a broken off read can lose MIDI."""
        parsers = [Parser() for _ in range(16)]
        try:
            while True:
                for cable, piece in unpack(bytes(self.device.read(INPUT, 64, 0))):
                    for message in parsers[cable].feed(piece):
                        for port in tuple(self.listeners):
                            if port.cable == cable:
                                port.take(message)
        except Exception as error:
            self.problem = error
        finally:
            self.release(self.device)

    def send(self, cable, message):
        if self.problem:
            raise RuntimeError('the MIDISPORT is gone')
        with self.locks[cable % 2]:
            for i in range(0, len(message), AT_ONCE):
                self.device.write(OUTPUTS[cable % 2], pack(cable, message[i:i + AT_ONCE]), PATIENCE)
        self.sent[cable] += len(message)


def find_all():
    import libusb_package
    return list(libusb_package.find(find_all=True, idVendor=VENDOR, idProduct=PRODUCT))


def let_go(device):
    import usb.util
    usb.util.dispose_resources(device)


class UsbMidi:
    """The device as patchbay.py wants it."""

    def __init__(self, find=find_all, release=let_go):
        self.find, self.release = find, release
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
                self.link = Link(found[0], self.release)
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
