#!/usr/bin/env python3
"""Measures USB routing on a real MIDISPORT, in about 25 seconds.

Take everything off the MIDISPORT and connect two MIDI cables: from OUT 1 to IN 1, and from OUT 2 to IN 2.
Stop other programs that use it, and stop USB routing on the page. Then: python3 livetest.py
On a Mac: mac/test.sh midi, which stops the editor itself.

It sends clock and notes to OUT 1. They come in at IN 1, this program passes them on to OUT 2, and they come in at IN 2.
The time between the two is what that adds, the MIDI cable and USB included. Nothing is written to the device.
"""
import tempfile
import time
from pathlib import Path

from patchbay import Live, Patchbay, leave, no_live, system_midi

SECONDS, BPM = 15, 150


def run(midi, live, plan, seconds):
    """What came in at both inputs, as lists of (message, time), what was sent, and when."""
    live.set(plan)
    time.sleep(.5)
    heard = {1: [], 2: []}
    ins, outs = midi.open_live(lambda number, message: number in heard and heard[number].append((tuple(message), time.perf_counter())))
    sent, times = [], []

    def send(*message):
        times.append(time.perf_counter())
        outs[1].send_message(message)
        sent.append(message)
    try:
        send(0xFA)
        begin = time.perf_counter()
        for tick in range(int(seconds * BPM * 24 / 60)):
            time.sleep(max(0, begin + tick * 60 / BPM / 24 - time.perf_counter()))
            send(0xF8)
            if tick % 6 == 0:
                send(0x90, 36 + tick // 6 % 60, 100)
            elif tick % 6 == 3:
                send(0x80, 36 + tick // 6 % 60, 0)
        send(0xFC)
        time.sleep(.3)
    finally:
        midi.close_live(ins, outs)
    return sent, heard, times


def main():
    midi = system_midi()
    if not midi.present():
        raise SystemExit('No MIDISPORT found, or two of them')
    with tempfile.TemporaryDirectory() as folder:
        live = Live(midi, Patchbay(midi, Path(folder) / 'test.json'))
        live.start()
        try:
            plan = dict(no_live(), on=True, routes=[[2]] + [[] for _ in range(7)])
            live.set(plan)
            deadline = time.monotonic() + 5
            while not live.ready and time.monotonic() < deadline:
                time.sleep(.1)
            if not live.ready:
                raise SystemExit(f'USB routing does not start: {live.error}')
            begin = time.perf_counter()
            midi.names()
            print(f'Looking up the names of the ports takes {(time.perf_counter() - begin) * 1000:.1f} ms; that is done only at the start')
            sent, heard, times = run(midi, live, plan, SECONDS)
            good = True
            for number in (1, 2):
                if [message for message, _ in heard[number]] != sent:
                    good = False
                    print(f'NOT OK: {len(heard[number])} messages at IN {number}, {len(sent)} sent. Check the cables, and that no other program sends')
            if good:
                late = sorted((b - a) * 1000 for (_, a), (_, b) in zip(heard[1], heard[2]))
                print(f'OK: all {len(sent)} messages arrived in the right order')
                slow = [(b - heard[1][0][1], (b - a) * 1000) for (_, a), (_, b) in zip(heard[1], heard[2]) if b - a > .005]
                print(f'More than 5 ms: {len(slow)} times' + ''.join(f'\n  {late:.1f} ms, {at:.1f} s after the start' for at, late in slow[:20]))
                once = sorted((at - begun) * 1000 for begun, (_, at) in zip(times, heard[1]))
                print(f'From OUT 1 to IN 1, without USB routing: {once[len(once) // 2]:.1f} ms as a rule, {once[int(len(once) * .99)]:.1f} ms in 99 of 100')
                print(f'Later by USB routing: {late[len(late) // 2]:.1f} ms as a rule, {late[int(len(late) * .99)]:.1f} ms in 99 of 100, {late[-1]:.1f} ms at most')
            for name, change, gone in (('Clock off', dict(clock=[False] * 8), (0xF8, 0xFA, 0xFC)), ('Start/stop off', dict(start=[False] * 8), (0xFA, 0xFC))):
                sent, heard, _ = run(midi, live, dict(plan, **change), 2)
                right = [message for message, _ in heard[2]] == [message for message in sent if message[0] not in gone]
                print(f'{"OK" if right else "NOT OK"}: {name}')
        finally:
            live.stop()


if __name__ == '__main__':
    try:
        main()
    except SystemExit as problem:
        print(problem)
    leave()
