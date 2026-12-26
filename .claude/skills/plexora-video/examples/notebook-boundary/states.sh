#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, no spatial step
# yet. ~10 minutes.
#   K0   Cell aggregates, 60 px                            K1   Boundaries of the Epithelial patches, 60 px
#   K2   (from K1) the same at 120 px, version 2           K3   every cell type at the edge compared by repair status
#   K4   CD8 T cells at the outer edge alone               K5   the share of the patches that is edge, by repair status
#   K6   every cell type at the edge over three groups
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
load A
prep add crc aggregates; prep params crc aggregates '{"source":"celltypes","radius":60}'; prep run crc aggregates; save K0
prep add crc boundary; prep params crc boundary '{"radius":60,"focus":"Epithelial"}'; prep run crc boundary; save K1
prep params crc boundary '{"radius":120}'; prep run crc boundary; save K2
EDGE='"what":"result","result":"boundary_Epithelial_r60_edge","replicate":"patient","confirmed":true'
compare() { load K1; prep add crc compare; prep params crc compare "{$2}"; prep run crc compare; save "$1"; }
compare K3 "$EDGE,\"by\":\"MMR\",\"reference\":\"pMMR\""
compare K4 "$EDGE,\"by\":\"MMR\",\"reference\":\"pMMR\",\"which\":[\"CD8 T cell, outer edge\"]"
compare K5 "${EDGE/_edge/},\"by\":\"MMR\",\"reference\":\"pMMR\""
compare K6 "$EDGE,\"by\":\"Group\""
