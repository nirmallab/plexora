#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, no spatial step
# yet. ~10 minutes.
#   H0   Hotspots of three cell types, nothing held in place   H1   the same with Epithelial held in place
#   H2   every cell type, Epithelial held in place
#   C1   (from H1) share of hot tissue, left against right     C2   shared against chance, left against right
#   C3   shared against chance, three groups
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
THREE='"celltype":["CD8 T cell","Macrophage","Endothelial"]'; HOLD='"fixed":["Epithelial"]'
hot() { load A; prep add crc hotspots; prep params crc hotspots "{\"source\":\"celltypes\",\"radius\":100,\"replicate\":\"patient\",$2}"; prep run crc hotspots; save "$1"; }
hot H0 "\"label\":\"hotspots\",$THREE"
hot H1 "\"label\":\"hotspots\",$THREE,$HOLD"
hot H2 "\"label\":\"hotspots\",$HOLD"
compare() { load H1; prep add crc compare; prep params crc compare "{\"what\":\"result\",\"result\":\"$2\",\"replicate\":\"patient\",\"confirmed\":true,$3}"; prep run crc compare; save "$1"; }
compare C1 hotspots '"by":"Side","reference":"Left"'
compare C2 hotspots_overlap '"by":"Side","reference":"Left"'
compare C3 hotspots_overlap '"by":"Group"'
