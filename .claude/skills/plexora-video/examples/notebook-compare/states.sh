#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A
# (state.sh) and saved with snap.sh. ~5 minutes. Coordinates are pixels at 0.325 um: 92 px is 30 um.
#   R    distance, interaction and eight neighborhoods run (the last video's steps)
#   N    ... the neighborhoods named (niches.json)
#   C1   dMMR against pMMR: the cell types' shares     C2  ... the markers    C3  ... the distances against chance
#   C4   ... the neighborhoods
#   G1   three groups: the cell types    G2  ... the markers    G3  ... the neighborhoods
#   V, VN   C1 and N with View in tissue pressed: the cell types, and the named neighborhoods, on every image
#   T1   four grades of immune cells: the cell types    T2  ... each against Absent
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
cp "$X/tissue.mjs" "$X/prep.mjs" "$X/stubs.mjs" "$X/colors.json" "$X/niche_colors.json" "$W"/
if [ ! -d "$W/snaps/R" ]; then
  load A
  prep add crc distance; prep params crc distance '{"source":"celltypes"}'; prep run crc distance
  prep add crc interaction; prep params crc interaction '{"source":"celltypes","radius":92}'; prep run crc interaction
  prep add crc neighborhoods; prep params crc neighborhoods '{"source":"celltypes","radius":92,"n":8}'; prep run crc neighborhoods
  save R
fi
load R
prep add crc name_groups; prep params crc name_groups "$(cat "$X/niches.json")"; prep run crc name_groups
prep colors crc neighborhoods_r92_n8_named niche_colors.json; save N
prep fold crc name_groups; (cd "$W" && node tissue.mjs); save VN; load N
cmp() {   # cmp <state> <what> <by>: one more Compare groups step, run
  prep add crc compare; prep params crc compare "{$2,$3,\"replicate\":\"patient\",\"confirmed\":true}"; prep run crc compare; save "$1"
}
CELLS='"what":"composition","source":"celltypes"'; MARK='"what":"expression"'; FAR='"what":"result","result":"distance_s20","measured":"chance"'
NBH='"what":"composition","source":"neighborhoods_r92_n8_named"'
MMR='"by":"MMR","reference":"pMMR"'
cmp C1 "$CELLS" "$MMR"; prep fold crc compare; (cd "$W" && node tissue.mjs); save V; load C1; cmp C2 "$MARK" "$MMR"; cmp C3 "$FAR" "$MMR"; cmp C4 "$NBH" "$MMR"
cmp G1 "$CELLS" '"by":"Group"'; cmp G2 "$MARK" '"by":"Group"'; cmp G3 "$NBH" '"by":"Group"'
cmp T1 "$CELLS" '"by":"TIL"'; cmp T2 "$CELLS" '"by":"TIL","reference":"Absent"'
