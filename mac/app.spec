# PyInstaller: puts Python, the libraries and the page together in one app. Used by mac/build.sh.
from pathlib import Path

ROOT = Path(SPECPATH).parent
NAME = 'MIDISPORT 8x8s'
VERSION = '0.1.0'

parts = Analysis([str(ROOT / 'mac/app.py')], pathex=[str(ROOT), str(ROOT / 'mac')], hiddenimports=['livetest', 'writetest'],
                 datas=[(str(ROOT / 'patchbay.html'), '.'), (str(ROOT / 'logo'), 'logo'), (str(ROOT / 'LICENSE'), '.'),
                        (str(ROOT / 'mac/THIRD-PARTY.md'), '.')],
                 excludes=['tkinter', 'unittest', 'pydoc', 'rtmidi'])
program = EXE(PYZ(parts.pure), parts.scripts, [], exclude_binaries=True, name=NAME, console=False)
BUNDLE(COLLECT(program, parts.binaries, parts.datas, name=NAME), name=f'{NAME}.app', icon=str(Path(DISTPATH) / 'icon.icns'),
       bundle_identifier='io.github.mediamagneethans.midisport-8x8s', version=VERSION,
       info_plist={'NSHighResolutionCapable': True, 'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True},
                   'LSApplicationCategoryType': 'public.app-category.music',
                   'NSHumanReadableCopyright': 'Not an official product of Midiman or M-Audio'})
