#!/bin/bash
# Builds "MIDISPORT 8x8s.app", with everything inside. Needs a Mac with Python 3.9 or newer and internet.
#   mac/build.sh FOLDER    the app comes in this folder; everything else there is only for building
set -eu
HERE=$(cd "$(dirname "$0")/.." && pwd)
[ $# = 1 ] || { sed -n 3p "$0"; exit 1; }
mkdir -p "$1"; OUT=$(cd "$1" && pwd)
"${PYTHON:-python3}" -m venv "$OUT/python"
"$OUT/python/bin/python3" -m pip install -q --no-cache-dir --disable-pip-version-check --only-binary :all: --require-hashes -r "$HERE/mac/requirements.txt"
mkdir -p "$OUT/icon.iconset"
for size in 16 32 128 256 512; do
  sips -z $size $size "$HERE/mac/icon.png" --out "$OUT/icon.iconset/icon_${size}x$size.png" >/dev/null
  sips -z $((size * 2)) $((size * 2)) "$HERE/mac/icon.png" --out "$OUT/icon.iconset/icon_${size}x$size@2x.png" >/dev/null
done
iconutil -c icns "$OUT/icon.iconset" -o "$OUT/icon.icns"
export PYINSTALLER_CONFIG_DIR="$OUT/cache"
"$OUT/python/bin/python3" -m PyInstaller --noconfirm --log-level WARN --distpath "$OUT" --workpath "$OUT/work" "$HERE/mac/app.spec"
