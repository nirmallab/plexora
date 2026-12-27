#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from the demo folder
# (demo_data.py). ~8 minutes.
#   A    nine tables as one dataset, their images linked, the patient sheet read, prepared (each image one piece of
#        tissue: its gaps are gaps between the fields the instrument imaged), counts normalized, cell types colored
#   C    A clustered (PCA & neighbors, Leiden at 0.6: 11 clusters)
#   M    C + Find markers, each patient counted once
#   G2   M compared, Healthy against IBD                           G3   M compared over the three diagnoses
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd); D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraMarkers}
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
want() { [ $# -eq 0 ] || [[ " $ONLY " == *" $1 "* ]] || [ -z "$ONLY" ]; }
ONLY="${2:-}"
cp "$X/prep.mjs" "$X/stubs.mjs" "$X/colors.json" "$W"/
if want A; then
  bash "$X/serve.sh" "$W"
  rm -rf "$D/Colon/scimap_analysis"
  prep tables crc Colon "$D"/Colon/*.h5ad
  for f in "$D"/Colon/*.h5ad; do c=$(basename "$f" .h5ad); prep image crc "$c" "$D/Images/$c.ome.tif" "$D/Images/${c}_mask.ome.tif"; done
  prep samples crc "$D/patients.csv"; prep mode crc custom
  prep run crc prepare; prep pieces crc one
  prep add crc normalize; prep run crc normalize
  prep colors crc cell_type colors.json
  save A
fi
if want C; then
  load A
  for s in pca cluster; do prep add crc $s; prep run crc $s; done
  prep fold crc none; save C
fi
if want M; then load C; prep add crc markers; prep params crc markers '{"replicate":"patient"}'; prep run crc markers; save M; fi
compare() { load M; prep add crc compare; prep params crc compare "{\"what\":\"result\",\"result\":\"markers_leiden_r0p6\",\"replicate\":\"patient\",\"confirmed\":true,$2}"; prep run crc compare; save "$1"; }
if want G2; then compare G2 '"by":"Group","reference":"Healthy"'; fi
if want G3; then compare G3 '"by":"Diagnosis","reference":"Healthy"'; fi
