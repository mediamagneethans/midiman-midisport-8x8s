#!/usr/bin/env python3
"""The patchbay editor as a Mac app: patchbay.py with a window of its own instead of the browser.

    --check               open the window, tell whether the page and the USB library work, and stop
    --test write | midi   the tests of writetest.py and livetest.py, without a window
"""
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT.parent)]   # In the repository; in the app everything is together.
import AppKit  # noqa: E402
import Foundation  # noqa: E402
import objc  # noqa: E402
import WebKit  # noqa: E402

import patchbay  # noqa: E402

NAME = 'MIDISPORT 8x8s'
FILE_NAME = 'midisport-configuration.json'
CHECK_TIME = 30
# While Live is on the Mac may not doze off; otherwise it may, but the app itself is never slowed down.
AWAKE = Foundation.NSActivityUserInitiated | Foundation.NSActivityLatencyCritical
NORMAL = Foundation.NSActivityUserInitiatedAllowingIdleSystemSleep


def item(title, action, key='', target=None):
    entry = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, key)
    entry.setTarget_(target)
    return entry


class PatchbayApp(AppKit.NSObject):
    def initWithEditor_check_(self, editor, check):
        self = objc.super(PatchbayApp, self).init()
        self.editor, self.check, self.begin = editor, check, time.monotonic()
        self.awake = self.activity = None
        return self

    # The program.

    def applicationDidFinishLaunching_(self, _):
        self.make_menu()
        self.make_window()
        threading.Thread(target=self.editor.server.serve_forever, daemon=True).start()
        self.editor.start()
        self.open_page()
        Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(1, self, 'tick:', None, True)
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    def applicationShouldTerminateAfterLastWindowClosed_(self, _):
        return not self.editor.live.on   # Live goes on without a window; a click in the Dock brings it back.

    def applicationShouldHandleReopen_hasVisibleWindows_(self, _, visible):
        if not visible:
            self.window.makeKeyAndOrderFront_(None)
        return True

    def applicationSupportsSecureRestorableState_(self, _):
        return True

    def applicationWillTerminate_(self, _):
        self.editor.stop()               # Ends the notes that are on.
        patchbay.leave()

    def tick_(self, _):
        live = self.editor.live.on
        if live != self.awake:
            info, old = Foundation.NSProcessInfo.processInfo(), self.activity
            self.activity = info.beginActivityWithOptions_reason_(AWAKE if live else NORMAL, 'MIDI')
            if old is not None:
                info.endActivity_(old)
            self.awake = live
        if self.check and (self.editor.lamps.watched or time.monotonic() - self.begin > CHECK_TIME):
            lamps = self.editor.lamps
            time.sleep(1)                # For the lamps to look for the device.
            good = bool(lamps.watched and not lamps.error)
            print(f'{"OK" if good else "NOT OK"}: page {"open" if lamps.watched else "not open"}, '
                  f'USB {lamps.error or "works"}, MIDISPORT {"found" if lamps.present else "not found"}', flush=True)
            os._exit(not good)

    # The window.

    def make_menu(self):
        bar = AppKit.NSMenu.alloc().init()
        for title, entries in (
                (NAME, (item(f'About {NAME}', 'orderFrontStandardAboutPanel:'), None, item(f'Hide {NAME}', 'hide:', 'h'), None,
                        item(f'Quit {NAME}', 'terminate:', 'q'))),
                ('Edit', (item('Undo', 'undo:', 'z'), item('Redo', 'redo:', 'Z'), None, item('Cut', 'cut:', 'x'), item('Copy', 'copy:', 'c'),
                          item('Paste', 'paste:', 'v'), item('Select All', 'selectAll:', 'a'))),
                ('Window', (item('Show Patchbay', 'show:', '1', self), item('Reload', 'reload:', 'r', self), None,
                            item('Minimize', 'performMiniaturize:', 'm'), item('Close', 'performClose:', 'w')))):
            menu = AppKit.NSMenu.alloc().initWithTitle_(title)
            for entry in entries:
                menu.addItem_(entry or AppKit.NSMenuItem.separatorItem())
            holder = AppKit.NSMenuItem.alloc().init()
            holder.setSubmenu_(menu)
            bar.addItem_(holder)
        AppKit.NSApp.setMainMenu_(bar)

    def make_window(self):
        style = (AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskMiniaturizable
                 | AppKit.NSWindowStyleMaskResizable)
        self.window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            Foundation.NSMakeRect(0, 0, 1240, 890), style, AppKit.NSBackingStoreBuffered, False)
        self.window.setTitle_(NAME)
        self.window.setReleasedWhenClosed_(False)
        self.window.setContentMinSize_(Foundation.NSMakeSize(390, 480))
        self.window.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
        settings = WebKit.WKWebViewConfiguration.alloc().init()
        settings.userContentController().addScriptMessageHandler_name_(self, 'patchbay')
        self.view = WebKit.WKWebView.alloc().initWithFrame_configuration_(self.window.contentView().bounds(), settings)
        self.view.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        self.view.setUnderPageBackgroundColor_(AppKit.NSColor.blackColor())
        self.window.contentView().addSubview_(self.view)
        self.window.center()
        self.window.setFrameAutosaveName_('patchbay')
        self.window.makeKeyAndOrderFront_(None)

    def open_page(self):
        url = Foundation.NSURL.URLWithString_(f'http://127.0.0.1:{self.editor.port}/')
        self.view.loadRequest_(Foundation.NSURLRequest.requestWithURL_(url))

    def show_(self, _):
        self.window.makeKeyAndOrderFront_(None)

    def reload_(self, _):
        self.open_page()

    # What the page asks: to save its configuration in a file, or to open one.

    def userContentController_didReceiveScriptMessage_(self, _, message):
        asked = message.body()
        try:
            if 'save' in asked:
                panel = AppKit.NSSavePanel.savePanel()
                panel.setNameFieldStringValue_(FILE_NAME)
                if panel.runModal() == AppKit.NSModalResponseOK:
                    Path(panel.URL().path()).write_text(str(asked['save']), encoding='utf-8')
            elif 'load' in asked:
                panel = AppKit.NSOpenPanel.openPanel()
                if panel.runModal() == AppKit.NSModalResponseOK:
                    self.give_(Path(panel.URL().path()).read_text(encoding='utf-8', errors='replace'))
        except OSError as error:
            tell('That file did not work', str(error))

    def give_(self, text):
        self.view.evaluateJavaScript_completionHandler_(f'load({json.dumps(text)});null', None)


def tell(title, text):
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(title)
    alert.setInformativeText_(text)
    alert.runModal()


def main():
    if sys.argv[1:2] == ['--test']:
        import livetest
        import writetest
        {'write': writetest, 'midi': livetest}[sys.argv[2]].main()
        return
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    try:
        editor = patchbay.Editor(patchbay.system_midi())
    except (OSError, SystemExit) as error:
        tell(f'{NAME} cannot start', str(error))
        raise SystemExit(1) from None
    delegate = PatchbayApp.alloc().initWithEditor_check_(editor, '--check' in sys.argv)
    app.setDelegate_(delegate)
    signal.signal(signal.SIGTERM, lambda *_: app.terminate_(None))
    app.run()


if __name__ == '__main__':
    try:
        main()
    except SystemExit as problem:
        if problem.code not in (None, 0, 1):
            print(problem)
        patchbay.leave()
