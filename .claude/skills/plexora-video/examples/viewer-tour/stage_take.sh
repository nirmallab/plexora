#!/bin/bash
# stage_take.sh <work dir> <take>  -- put a take's files in the work dir: its
# storyboard.js is ui.js (the shared viewer targets) + the take's own; its
# video.json gets @WORK@ = work dir, @APP@ = the scratch server URL.
set -e
W=$1; T=$2; X=$(cd "$(dirname "$0")" && pwd)
rm -rf "$W/takes/$T"; mkdir -p "$W/takes/$T"
cat "$X/ui.js" "$X/takes/$T/storyboard.js" > "$W/takes/$T/storyboard.js"
ln -sf "$X/stubs.mjs" "$W/takes/$T/stubs.mjs"
sed -e "s#@WORK@#file://$W#g" -e "s#@APP@#http://127.0.0.1:8791#g" "$X/takes/$T/video.json" > "$W/takes/$T/video.json"
