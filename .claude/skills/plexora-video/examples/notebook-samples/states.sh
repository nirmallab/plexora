#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, no spatial step
# yet. ~4 minutes.
#   P1   Cell composition        P2   (from P1) Marker expression
#   P3   the share of each cell type by repair status   P4   the same per mm²   P5   the share over three groups
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
load A
prep add crc composition; prep params crc composition '{"source":"celltypes"}'; prep run crc composition; save P1
prep add crc expression; prep params crc expression '{"source":"celltypes"}'; prep run crc expression; save P2
compare() { load P2; prep add crc compare; prep params crc compare "{\"replicate\":\"patient\",\"confirmed\":true,$2}"; prep run crc compare; save "$1"; }
compare P3 '"what":"composition","by":"MMR","reference":"pMMR"'
compare P4 '"what":"density","by":"MMR","reference":"pMMR"'
compare P5 '"what":"composition","by":"Group"'
