#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from the demo folder
# (demo_data.py). ~10 minutes.
#   A    nine tables as one dataset, their images linked, the patient sheet read, prepared (each image one piece of
#        tissue: its gaps are gaps between the fields the instrument imaged), counts normalized to 200 a cell (as in
#        From counts to a map: the middle cell holds 190), cell types colored
#   P    A with its components (PCA & neighbors) and a UMAP of the marker values, seed 0
#   B    P + Batch correction by sample (Harmony, strength 2), checked on the cell types
#   T    B with the same step run again at Mixing strength 10
#   Z    the same at Mixing strength 0 (for the numbers of the scenes; not filmed)
#   K    B with the step run by ComBat instead (for the numbers of the scenes; not filmed)
#   U    B + a UMAP, which takes the corrected values by itself, seed 0
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd); D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraBatches}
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
  prep add crc normalize; prep params crc normalize '{"target":200}'; prep run crc normalize
  prep colors crc cell_type colors.json
  save A
fi
if want P; then load A; prep add crc pca; prep run crc pca; prep add crc umap; prep params crc umap '{"seed":0}'; prep run crc umap; prep fold crc none; save P; fi
if want B; then load P; prep add crc batch; prep params crc batch '{"labels":"cell_type"}'; prep run crc batch; save B; fi
if want T; then load B; prep params crc batch '{"labels":"cell_type","theta":10}'; prep run crc batch; save T; fi
if want Z; then load B; prep params crc batch '{"labels":"cell_type","theta":0}'; prep run crc batch; save Z; fi
if want K; then load B; prep params crc batch '{"labels":"cell_type","method":"combat"}'; prep run crc batch; save K; fi
if want U; then load B; prep add crc umap; prep params crc umap '{"seed":0}'; prep run crc umap; save U; fi
