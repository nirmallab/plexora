#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, no spatial step
# yet. ~3 minutes.
#   J1   Cell-cell interaction within 92 px, each patient once
#   J2   its 66 pairs compared by repair status        J3  five pairs named first, the same comparison again
#   J4   (from J1) the pairs over three groups
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
bash "$X/snap.sh" load "$W" A | tail -1
prep add crc interaction; prep params crc interaction '{"source":"celltypes","radius":92,"replicate":"patient"}'; prep run crc interaction; save J1
CMP='"what":"result","result":"interaction_r92","replicate":"patient","confirmed":true'
prep add crc compare; prep params crc compare "{$CMP,\"by\":\"MMR\",\"reference\":\"pMMR\"}"; prep run crc compare; save J2
prep params crc compare '{"pair_a":["Epithelial"],"pair_b":["CD4 T cell","CD8 T cell","Macrophage","T cell","Treg"]}'; prep run crc compare; save J3
bash "$X/snap.sh" load "$W" J1 | tail -1
prep add crc compare; prep params crc compare "{$CMP,\"by\":\"Group\"}"; prep run crc compare; save J4
