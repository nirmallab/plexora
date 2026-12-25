#!/bin/bash
# state.sh <work dir>  -- the real work before the filming, unfilmed: a fresh server, 43 tables as one notebook with
# their images linked and the patient sheet read, Prepare, the quality review applied, the gates of gates.json set in
# the viewer, and the ready-made cell types of the graph. Saved as "Q" (after quality) and "A". ~15 minutes.
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd); D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraCompare}
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
cp "$X/prep.mjs" "$X/stubs.mjs" "$X/gates.json" "$X/colors.json" "$W"/
bash "$X/serve.sh" "$W"
prep tables crc CRC "$D"/CRC/*.csv
for f in "$D"/CRC/*.csv; do c=$(basename "$f" .csv); prep image crc "$c" "$D/Images/$c.ome.tif" "$D/Images/${c}_mask.ome.tif"; done
prep samples crc "$D/patients.csv"
prep run crc prepare; prep mode crc custom
prep add crc quality; prep run crc quality
prep review crc '{"images":{"choice":"keep"},"small":{"choice":"exclude"},"large":{"choice":"exclude"},"dna":{"choice":"exclude"},"fold":{"choice":"exclude"},"bright":{"choice":"keep"},"saturated":{"choice":"exclude"},"isolated":{"choice":"keep"},"crowded":{"choice":"keep"},"edge":{"choice":"keep"},"fragments":{"choice":"keep"}}'
prep apply crc
bash "$X/snap.sh" save "$W" Q
prep lognorm CRC_01; prep add crc gate
# three at a time; a page that was slow to open is done again on its own
for f in "$D"/CRC/*.csv; do basename "$f" .csv; done | (cd "$W" && xargs -P 3 -I{} bash -c 'node prep.mjs gates {} gates.json > gates-{}.log 2>&1 || node prep.mjs gates {} gates.json > gates-{}.log 2>&1 || { echo "no gates: {}"; exit 255; }')
# every gate is set in the viewer, so the Gate on the data step has nothing left to apply
prep add crc celltypes; prep fold crc celltypes; prep celltypes crc graph Colon "Colorectal cancer"; prep fold crc celltypes
prep celltypes crc combine; prep colors crc celltypes colors.json
bash "$X/snap.sh" save "$W" A
