#!/bin/bash
# stage_take.sh <work dir> <take>  -- put a take's files in the work dir: its storyboard.js
# is ui.js (the shared targets and helpers) + the take's own; its video.json gets
# @WORK@ = work dir, @APP@ = the scratch server, @NB@ = the notebook prep.mjs made,
# @DS@ = the dataset id (both from <work>/ids.json).
set -e
W=$1; T=$2; X=$(cd "$(dirname "$0")" && pwd)
NB=$(python3 -c "import json;print(json.load(open('$W/ids.json')).get('notebook',''))" 2>/dev/null || true)
DS=$(python3 -c "import json;print(json.load(open('$W/ids.json')).get('dataset',''))" 2>/dev/null || true)
rm -rf "$W/takes/$T"; mkdir -p "$W/takes/$T"
cat "$X/ui.js" "$X/takes/$T/storyboard.js" > "$W/takes/$T/storyboard.js"
ln -sf "$X/stubs.mjs" "$W/takes/$T/stubs.mjs"
sed -e "s#@WORK@#file://$W#g" -e "s#@APP@#http://127.0.0.1:${PV_PORT:-8791}#g" -e "s#@NB@#$NB#g" -e "s#@DS@#$DS#g" \
  "$X/takes/$T/video.json" > "$W/takes/$T/video.json"
