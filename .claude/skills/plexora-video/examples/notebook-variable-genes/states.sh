#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from the demo folder
# (demo_data.py). ~8 minutes.
#   A    nine tables as one dataset, their images linked, the patient sheet read, prepared (each image one piece of
#        tissue: its gaps are gaps between the fields the instrument imaged), counts normalized, cell types colored
#   K1   Spatially variable genes, each patient counted once        K2   the same within each cell type (version 2)
#   K3   K1 read over the 20 nearest cells                          K4   K1 compared, Healthy against IBD
#   K5   K1 compared over the three diagnoses
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd); D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraPattern}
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
svg() { load A; prep add crc svg; prep params crc svg "$1"; prep run crc svg; }
if want K1; then svg '{"replicate":"patient"}'; save K1; fi
if want K2; then load K1; prep params crc svg '{"within":true,"labels":"cell_type"}'; prep run crc svg; save K2; fi
if want K3; then load K1; prep params crc svg '{"knn":20}'; prep run crc svg; save K3; fi
compare() { load K1; prep add crc compare; prep params crc compare "{\"what\":\"result\",\"result\":\"svg_k6\",\"replicate\":\"patient\",\"confirmed\":true,$2}"; prep run crc compare; save "$1"; }
if want K4; then compare K4 '"by":"Group","reference":"Healthy"'; fi
if want K5; then compare K5 '"by":"Diagnosis","reference":"Healthy"'; fi
