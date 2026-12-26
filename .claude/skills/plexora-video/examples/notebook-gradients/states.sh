#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, no spatial step
# yet. ~5 minutes.
#   G1   Distance gradients from Epithelial, 300 px, every marker in every cell type, each patient once
#   G2   PD-L1 in macrophages, named first, by repair status      G3   the same trend, left and right side
#   G4   (from G1) the same trend over three groups
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
bash "$X/snap.sh" load "$W" A | tail -1
prep add crc gradients
prep params crc gradients '{"source":"celltypes","reference":["Epithelial"],"max_distance":300}'
prep run crc gradients; save G1
CMP='"what":"result","result":"gradients_Epithelial_md300","replicate":"patient","confirmed":true,"which":["PD-L1 in Macrophage"]'
prep add crc compare; prep params crc compare "{$CMP,\"by\":\"MMR\",\"reference\":\"pMMR\"}"; prep run crc compare; save G2
prep params crc compare '{"by":"Side","reference":"Left"}'; prep run crc compare; save G3
bash "$X/snap.sh" load "$W" G1 | tail -1
prep add crc compare; prep params crc compare "{$CMP,\"by\":\"Group\"}"; prep run crc compare; save G4
