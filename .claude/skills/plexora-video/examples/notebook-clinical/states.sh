#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state N of the
# last video (../notebook-compare/state.sh and states.sh, same work dir and demo folder). ~3 minutes.
#   O    the outcomes added to the patient sheet
#   P1   did it come back? the cell types      P2  ... the neighborhoods
#   P3   how soon: the cell types              P4  ... a curve for each repair status
#   P5   ... the cell types, adjusted for repair status      P6  ... time to death
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd); D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraCompare}
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
bash "$X/snap.sh" load "$W" N | tail -1
prep samples crc "$D/patients_outcomes.csv" | cut -c1-120; save O
one() {   # one <state> <tool> <settings>
  prep add crc "$2"; prep params crc "$2" "{$3,\"replicate\":\"patient\",\"confirmed\":true}"; prep run crc "$2"; save "$1"
}
CELLS='"what":"composition","source":"celltypes"'; NBH='"what":"composition","source":"neighborhoods_r92_n8_named"'
BACK='"outcome":"Recurred","responder":"yes"'; SOON='"time":"Recurrence days","event":"Recurred"'
one P1 association "$CELLS,$BACK"; one P2 association "$NBH,$BACK"
one P3 survival "$CELLS,$SOON"; one P4 survival "\"what\":\"group\",\"group\":\"MMR\",$SOON"
one P5 survival "$CELLS,$SOON,\"adjust\":[\"MMR\"]"; one P6 survival "$CELLS,\"time\":\"Survival days\",\"event\":\"Died\""
