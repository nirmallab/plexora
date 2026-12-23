#!/bin/bash
# stage_take.sh <work dir> <take>  -- put a take's files in the work dir: its storyboard.js
# is ui.js (the shared targets and helpers) + the take's own; its video.json gets
# @WORK@ = work dir, @APP@ = the scratch server, and @CRC@, @TON@, @H5@, @ZARR@, @NB2@ =
# the notebooks prep.mjs recorded in <work>/ids.json under crc, ton, h5, zarr, nb2.
set -e
W=$1; T=$2; X=$(cd "$(dirname "$0")" && pwd)
rm -rf "$W/takes/$T"; mkdir -p "$W/takes/$T"
cat "$X/ui.js" "$X/takes/$T/storyboard.js" > "$W/takes/$T/storyboard.js"
ln -sf "$X/stubs.mjs" "$W/takes/$T/stubs.mjs"
python3 - "$W" "$X/takes/$T/video.json" "$W/takes/$T/video.json" "${PV_PORT:-8791}" <<'EOF'
import json, os, re, sys
work, src, dst, port = sys.argv[1:]
ids = json.load(open(os.path.join(work, "ids.json"))) if os.path.exists(os.path.join(work, "ids.json")) else {}
s = open(src).read().replace("@WORK@", "file://" + work).replace("@APP@", "http://127.0.0.1:" + port)
def one(m):
    v = ids.get(m.group(1).lower())
    if not v:
        sys.exit(f"stage_take: no {m.group(1).lower()} in ids.json")
    return v
open(dst, "w").write(re.sub(r"@([A-Z0-9]+)@", one, s))
EOF
