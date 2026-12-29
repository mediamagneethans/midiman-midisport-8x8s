#!/usr/bin/env python3
"""Runs the app from the repository with a simulated MIDISPORT, on a Mac: windowtest.py FOLDER_FOR_PICTURES"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import app  # noqa: E402
import patchbay  # noqa: E402
import test_usbmidi  # noqa: E402
import usbmidi  # noqa: E402

PICTURES = Path(sys.argv[1])
asked = []


class Tested(app.PatchbayApp):
    def initWithEditor_check_(self, editor, check):
        self = super().initWithEditor_check_(editor, check)
        threading.Thread(target=steps, args=(self,), daemon=True).start()
        return self

    def userContentController_didReceiveScriptMessage_(self, _, message):
        asked.append(message.body())    # Instead of the panels, which wait for a person.

    def script_(self, text):
        self.view.evaluateJavaScript_completionHandler_(text, None)


def until(what, true, seconds=20):
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() > end:
            raise AssertionError(f'did not happen: {what}')
        time.sleep(.05)
    print('OK:', what, flush=True)


def steps(one):
    def main(action, value=None):
        one.performSelectorOnMainThread_withObject_waitUntilDone_(action, value, True)

    def picture(name):
        time.sleep(1.5)
        subprocess.run(['/usr/sbin/screencapture', '-x', str(PICTURES / name)], check=False)

    try:
        editor = one.editor
        until('the page reads the programs', lambda: editor.patchbay.last and not editor.patchbay.busy)
        picture('programs.png')
        main('script:', "$('save').onclick();null")
        until('saving asks the app', lambda: asked and 'save' in asked[-1])
        saved = json.loads(asked[-1]['save'])
        assert len(saved['programs']) == 8
        main('script:', "$('load').onclick();null")
        until('loading asks the app', lambda: 'load' in asked[-1])
        saved.pop('live')  # Else the page sets it a moment later, over what is set here below.
        saved['names']['inputs'][0] = "Test 'one'"
        main('give:', json.dumps(saved))
        until('a loaded file reaches the page', lambda: editor.patchbay.names['inputs'][0] == "Test 'one'")
        editor.live.set(dict(patchbay.no_live(), on=True, clock=[False] * 8, routes=[[2, 5]] + [[] for _ in range(7)]))
        until('Live is ready', lambda: editor.live.ready)
        until('the Mac stays awake for Live', lambda: one.awake)
        main('script:', "$('live').click();null")
        picture('live.png')
        main('shut:')
        time.sleep(2)
        editor.live.midi.connected().device.hear(0, b'\x90\x24\x40')
        until('Live goes on without a window', lambda: editor.live.midi.sent()[5] == 3)
        main('show:')
        until('the window comes back', lambda: one.window.isVisible())
        editor.live.set(dict(editor.patchbay.live, on=False))
        until('Live off ends the note', lambda: editor.live.midi.sent()[5] == 6)
        time.sleep(1)
        main('shut:')
        time.sleep(8)
        print('NOT OK: the app did not stop with its window', flush=True)
    except BaseException:
        traceback.print_exc()
        picture('error.png')
    os._exit(1)


def shut_(self, _):
    self.window.performClose_(None)


Tested.shut_ = shut_
PICTURES.mkdir(exist_ok=True)
subprocess.run(['/usr/sbin/screencapture', '-x', str(PICTURES / 'before.png')], check=False)   # Without us.
device = test_usbmidi.Device()
patchbay.system_midi = lambda control=None: usbmidi.UsbMidi(lambda: [device], lambda one: None, test_usbmidi.Pipes)
patchbay.Editor.__init__.__defaults__ = (Path(tempfile.mkdtemp()) / 'patchbay.json', *patchbay.Editor.__init__.__defaults__[1:])
app.PatchbayApp = Tested
sys.argv[1:] = []
app.main()
