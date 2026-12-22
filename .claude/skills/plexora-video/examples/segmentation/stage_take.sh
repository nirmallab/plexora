#!/bin/bash
# stage_take.sh <work dir> <take>  -- put a take's files in the work dir: its
# storyboard.js is ui.js (the shared targets) + the take's own; its video.json gets
# @WORK@ = the work dir as a file:// URL, @DIR@ = the work dir as a path (the takes'
# shared "storage": localStorage carried from take to take), @APP@ = the scratch server
# URL (PV_PORT, default 8796).
set -e
W=$1; T=$2; X=$(cd "$(dirname "$0")" && pwd); PORT=${PV_PORT:-8796}
rm -rf "$W/takes/$T"; mkdir -p "$W/takes/$T"
cat "$X/ui.js" "$X/takes/$T/storyboard.js" > "$W/takes/$T/storyboard.js"
ln -sf "$X/stubs.mjs" "$W/takes/$T/stubs.mjs"
sed -e "s#@WORK@#file://$W#g" -e "s#@DIR@#$W#g" -e "s#@APP@#http://127.0.0.1:$PORT#g" "$X/takes/$T/video.json" > "$W/takes/$T/video.json"
