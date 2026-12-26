#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, no spatial step
# yet. ~4 minutes.
#   N1   Neighborhood detection within 92 px, 12 of them        N2   its stability checked
#   N3   the 12 named, the four T cell ones as one               N4   (from N3) their shares compared by repair status
#   N5   (from N3) their shares over three groups
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd); export PV_PORT=${PV_PORT:-8799}
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
bash "$X/snap.sh" load "$W" A | tail -1
prep add crc neighborhoods; prep params crc neighborhoods '{"source":"celltypes","radius":92,"n":12}'; prep run crc neighborhoods; save N1
prep stable crc neighborhoods; save N2
prep add crc name_groups; prep params crc name_groups '{"source":"neighborhoods_r92_n12","names":{"domain_0":"Unnamed immune","domain_1":"Macrophage area","domain_2":"T cell area","domain_3":"B cell area","domain_4":"T cell area","domain_5":"Unnamed","domain_6":"Tumor edge","domain_7":"T cell area","domain_8":"Muscle","domain_9":"T cell area","domain_10":"Tumor center","domain_11":"Vessels"}}'; prep run crc name_groups; save N3
CMP='"what":"composition","source":"neighborhoods_r92_n12_named","replicate":"patient","confirmed":true'
prep add crc compare; prep params crc compare "{$CMP,\"by\":\"MMR\",\"reference\":\"pMMR\"}"; prep run crc compare; save N4
bash "$X/snap.sh" load "$W" N3 | tail -1
prep add crc compare; prep params crc compare "{$CMP,\"by\":\"Group\"}"; prep run crc compare; save N5
