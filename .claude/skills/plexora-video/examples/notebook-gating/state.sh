#!/bin/bash
# state.sh <work dir>  -- the real work before the filming, unfilmed: a fresh server, five tables as one notebook,
# Prepare, the quality step with video 3's decisions applied, the image's channel names; saved as state "A".
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd); D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraQuality}
prep() { (cd "$W" && node prep.mjs "$@"); }
cp "$X/prep.mjs" "$X/stubs.mjs" "$X/gates.json" "$X/colors.json" "$W"/
bash "$X/serve.sh" "$W"
prep tables skin Skin "$D"/Skin/Sample_{1,2,3,4,5}.csv
prep image skin Sample_5 "$D/Images/Sample_5.ome.tif" "$D/Images/Sample_5_mask.ome.tif"
prep run skin prepare; prep mode skin custom; prep warm "http://127.0.0.1:${PV_PORT:-8791}/"
prep add skin quality; prep run skin quality
prep review skin '{"cycles":{"choice":"exclude","through":2,"out":[],"lost":true},"small":{"choice":"exclude"},"large":{"choice":"exclude"},"fold":{"choice":"exclude"},"edge":{"choice":"exclude"},"fragments":{"choice":"exclude"},"bright":{"choice":"keep"},"isolated":{"choice":"keep"},"crowded":{"choice":"keep"}}'
prep apply skin
prep channels Sample_5 "$D/Skin/Sample_5.csv"
bash "$X/snap.sh" save "$W" A
