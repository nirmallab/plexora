#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, no spatial step
# yet. ~8 minutes.
#   K0   Cell polarization of 16 markers, by cell type         K1   the same, pointing toward cell types
#   K3   (from K0) every pair compared by repair status        K4   PD-1 toward PD-L1 alone, by repair status
#   K5   the same pair by side of the bowel                    K6   every pair over three groups
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
for k in "K0 markers" "K1 types"; do
  set -- $k; load A
  prep add crc polarization; prep params crc polarization "{\"source\":\"celltypes\",\"toward\":\"$2\",\"label\":\"polar_$2\"}"
  prep run crc polarization; save "$1"
done
ASK='"what":"result","result":"polar_markers","replicate":"patient","confirmed":true'
PAIR='"polar_marker":["PD-1"],"polar_toward":["PD-L1"],"polar_in":["All cells"]'
compare() { load K0; prep add crc compare; prep params crc compare "{$ASK,$2}"; prep run crc compare; save "$1"; }
compare K3 '"by":"MMR","reference":"pMMR"'
compare K4 "$PAIR,\"by\":\"MMR\",\"reference\":\"pMMR\""
compare K5 "$PAIR,\"by\":\"Side\",\"reference\":\"Left\""
compare K6 '"by":"Group"'
