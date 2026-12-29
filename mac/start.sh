#!/bin/bash
# What the app does: start the editor when it does not run yet, and open its page.
PLACE=$(cd "$(dirname "$0")" && pwd)
URL=http://localhost:8808/
answers() { curl -fs -m 2 "${URL}state" 2>/dev/null | grep -q '"present"'; }
if ! answers; then
  PYTHONDONTWRITEBYTECODE=1 nohup "$PLACE/python/bin/python3" "$PLACE/patchbay.py" --until-closed </dev/null >"$PLACE/log.txt" 2>&1 &
  for _ in $(seq 40); do answers && break; sleep .25; done
  answers || { echo "The patchbay did not start. $(tail -3 "$PLACE/log.txt")" >&2; exit 1; }
fi
open "$URL"
