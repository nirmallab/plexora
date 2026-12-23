#!/bin/bash
# stage_take.sh <work dir> <take>  -- put a take's files in the work dir: its storyboard.js
# is ui.js (the shared targets) + the take's own; its video.json gets @WORK@ = the work dir
# as a file:// URL, @DIR@ = the work dir as a path, @APP@ = the scratch Plexora (PV_PORT,
# default 8791), @PORTAL@ = the local portal (http://127.0.0.1:8799), @CODE@ = the pending
# device code portal_seed.py started (portal.json).
set -e
W=$1; T=$2; X=$(cd "$(dirname "$0")" && pwd); PORT=${PV_PORT:-8791}
CODE=$([ -f "$W/portal.json" ] && python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['code'])" "$W/portal.json" || echo none)
rm -rf "$W/takes/$T"; mkdir -p "$W/takes/$T"
cat "$X/ui.js" "$X/takes/$T/storyboard.js" > "$W/takes/$T/storyboard.js"
ln -sf "$X/stubs.mjs" "$W/takes/$T/stubs.mjs"
sed -e "s#@WORK@#file://$W#g" -e "s#@DIR@#$W#g" -e "s#@APP@#http://127.0.0.1:$PORT#g" \
    -e "s#@PORTAL@#http://127.0.0.1:8799#g" -e "s#@CODE@#$CODE#g" "$X/takes/$T/video.json" > "$W/takes/$T/video.json"
