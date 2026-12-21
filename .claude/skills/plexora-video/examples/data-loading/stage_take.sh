#!/bin/bash
# stage_take.sh <work dir> <take>  -- link a take's files into the work dir and
# fill in its video.json (@WORK@ = work dir, @APP@ = scratch server URL).
set -e
W=$1; T=$2; X=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$W/takes/$T"
for f in "$X/takes/$T"/*; do [ "$(basename "$f")" = video.json ] || ln -sf "$f" "$W/takes/$T/"; done
ln -sf "$X/stubs.mjs" "$W/takes/$T/stubs.mjs"
sed -e "s#@WORK@#file://$W#g" -e "s#@APP@#http://127.0.0.1:8791#g" -e "s#@DATASET@#${DATASET:-}#g" "$X/takes/$T/video.json" > "$W/takes/$T/video.json"
