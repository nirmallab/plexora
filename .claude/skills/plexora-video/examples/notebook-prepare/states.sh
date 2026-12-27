#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from the demo folder
# (demo_data.py). ~8 minutes.
#   A    nine tables as one dataset, their images linked, the patient sheet read, prepared (each image one piece of
#        tissue: its gaps are gaps between the fields the instrument imaged), counts normalized to the default 10,000,
#        cell types colored
#   O    A without Normalize: where the first take starts
#   D    A + PCA & neighbors: component 1 follows the counts per cell
#   P    counts normalized to 200 instead, PCA & neighbors run again
#   U    P + UMAP, seed 0, colored by cell type
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd); D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraPrepare}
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
  prep colors crc cell_type colors.json; prep fold crc none
  save O
  prep add crc normalize; prep run crc normalize; prep fold crc none; save A
fi
if want D; then load A; prep add crc pca; prep run crc pca; prep fold crc none; save D; fi
if want P; then load D; prep params crc normalize '{"target":200}'; prep run crc normalize; prep run crc pca; prep fold crc none; save P; fi
if want U; then
  load P; prep add crc umap; prep params crc umap '{"seed":0,"color":"cell_type"}'; prep run crc umap; prep fold crc none; save U
fi
