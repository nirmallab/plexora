#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, no spatial step
# yet. ~4 minutes.
#   D1   Spatial distance, 20 shuffles, each patient once
#   D2   ten pairs named first, by repair status, As measured      D3   the same, Against chance
#   D4   (from D1) the same pairs over three groups, Against chance
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
bash "$X/snap.sh" load "$W" A | tail -1
prep add crc distance; prep params crc distance '{"source":"celltypes","replicate":"patient"}'; prep run crc distance; save D1
CMP='"what":"result","result":"distance_s20","replicate":"patient","confirmed":true,"pair_a":["Epithelial"],"pair_b":["CD4 T cell","CD8 T cell","Macrophage","T cell","Treg"]'
prep add crc compare; prep params crc compare "{$CMP,\"by\":\"MMR\",\"reference\":\"pMMR\",\"measured\":\"distance\"}"; prep run crc compare; save D2
prep params crc compare '{"measured":"chance"}'; prep run crc compare; save D3
bash "$X/snap.sh" load "$W" D1 | tail -1
prep add crc compare; prep params crc compare "{$CMP,\"by\":\"Group\"}"; prep run crc compare; save D4
