#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A
# (state.sh) and saved with snap.sh. ~4 minutes. Coordinates are pixels at 0.325 um: 92 px is 30 um.
#   D1   Spatial distance run
#   I1   ... Cell-cell interaction within 30 um
#   N0   ... Neighborhood detection within 30 um, ten of them (the default)
#   N1   ... eight    N2  ... named (niches.json: the suggested names, the epithelial one called Tumor)
#   C1   ... Compare groups, dMMR against pMMR: the cell types' shares
#   C2   ... the distances as measured    C3  ... against chance    C4  ... the interactions
#   C5   ... the named neighborhoods' shares
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" | tail -2); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$X/colors.json" "$X/niche_colors.json" "$W"/
load A
prep add crc distance; prep params crc distance '{"source":"celltypes"}'; prep run crc distance; save D1
prep add crc interaction; prep params crc interaction '{"source":"celltypes","radius":92}'; prep run crc interaction; save I1
prep add crc neighborhoods; prep params crc neighborhoods '{"source":"celltypes","radius":92}'; prep run crc neighborhoods; save N0
prep params crc neighborhoods '{"source":"celltypes","radius":92,"n":8}'; prep run crc neighborhoods; save N1
prep add crc name_groups; prep params crc name_groups "$(cat "$X/niches.json")"; prep run crc name_groups
prep colors crc neighborhoods_r92_n8_named niche_colors.json; save N2
G='"by":"MMR","replicate":"patient","reference":"pMMR","confirmed":true'
prep add crc compare; prep params crc compare "{\"what\":\"composition\",\"source\":\"celltypes\",$G}"; prep run crc compare; save C1
prep add crc compare; prep params crc compare "{\"what\":\"result\",\"result\":\"distance_s20\",\"measured\":\"distance\",$G}"; prep run crc compare; save C2
prep params crc compare "{\"what\":\"result\",\"result\":\"distance_s20\",\"measured\":\"chance\",$G}"; prep run crc compare; save C3
prep add crc compare; prep params crc compare "{\"what\":\"result\",\"result\":\"interaction_r92\",$G}"; prep run crc compare; save C4
prep add crc compare; prep params crc compare "{\"what\":\"composition\",\"source\":\"neighborhoods_r92_n8_named\",$G}"; prep run crc compare; save C5
