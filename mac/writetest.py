#!/usr/bin/env python3
"""Tests writing on a real MIDISPORT, with program 8. Keeps a copy of all programs first and puts program 8 back."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # In the repository; once installed they are side by side.
from patchbay import Patchbay, decode, encode, system_midi  # noqa: E402

NUMBER = 8


def programs(patchbay):
    patchbay.read()
    return [decode(bytes.fromhex(one)) for one in patchbay.last['programs']]


def test(patchbay, keep):
    """True when everything went well. keep(programs) saves them before anything is written."""
    before = programs(patchbay)
    keep(before)
    changed = [list(outs) for outs in before[NUMBER - 1]]
    changed[0] = sorted(set(changed[0]) ^ {8})   # Input 1 to output 8: on when it was off, or the other way round.
    good = True
    try:
        for text, routes in (('the same again', before[NUMBER - 1]), ('one cable different', changed)):
            patchbay.write(encode(NUMBER, routes))
            right = programs(patchbay) == [*before[:NUMBER - 1], routes]
            good = good and right
            print(f'{"OK" if right else "NOT OK"}: program {NUMBER} written, {text}, and all eight read back')
            if not right:
                break
    except RuntimeError as error:
        good = False
        print(f'NOT OK: {error}')
    for _ in range(3):
        try:
            patchbay.write(encode(NUMBER, before[NUMBER - 1]))
            if programs(patchbay) == before:
                print(f'OK: program {NUMBER} is as it was, and so are the others')
                return good
        except RuntimeError as error:
            print(f'  {error}')
    print(f'NOT OK: program {NUMBER} could not be put back. Load the copy on the page and write it from there')
    return False


def main():
    midi, status = system_midi(), 1
    folder = Path.home() / '.config' / 'midisport-8x8s'
    names = Patchbay(midi, folder / 'patchbay.json').names
    copy = folder / time.strftime('before-write-test-%Y%m%d-%H%M%S.json')

    def keep(found):
        folder.mkdir(parents=True, exist_ok=True)
        copy.write_text(json.dumps(dict(programs=found, names=names), indent=1))
        print(f'A copy of all eight programs, for Load configuration on the page, is in {copy}')

    try:
        if not midi.present():
            raise RuntimeError('No MIDISPORT found. Is it on, connected, and is Mode on USB?')
        with tempfile.TemporaryDirectory() as temp:
            status = 0 if test(Patchbay(midi, Path(temp) / 'test.json'), keep) else 1
    except RuntimeError as error:
        print(f'STOPPED: {error}')
    sys.stdout.flush()
    os._exit(status)


if __name__ == '__main__':
    main()
