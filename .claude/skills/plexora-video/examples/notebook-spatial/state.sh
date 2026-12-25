#!/bin/bash
# state.sh <work dir>  -- the real work before the filming, unfilmed: a fresh server, twelve tables as one notebook
# with their images linked and the patient sheet read, Prepare, the quality review applied, the gates of gates.json
# set in the viewer, Auto gate for the rest, and the ready-made cell types of the graph. Saved as "Q" (after quality) and "A".
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd); D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraSpatial}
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
prep lognorm CRC_04; prep add crc gate
for f in "$D"/CRC/*.csv; do prep gates "$(basename "$f" .csv)" gates.json; done
prep fold crc gate; prep gate crc both
prep add crc celltypes; prep fold crc celltypes; prep celltypes crc graph Colon "Colorectal cancer"; prep fold crc celltypes
prep celltypes crc combine; prep colors crc celltypes colors.json
bash "$X/snap.sh" save "$W" A
