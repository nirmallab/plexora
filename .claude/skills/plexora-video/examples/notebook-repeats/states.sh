#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, nothing compared.
# ~5 minutes.
#   C1   Compare groups on MMR, each image counted     C2   the same step run again, each patient counted once
#   G3   and two more, over the three groups: each image, then each patient
#   M    C2 and Mixed model on MMR                     F    M and Fold change, CRC_35 to CRC_35b
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" 2>&1 | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
compare() { prep params crc compare "{\"what\":\"composition\",\"source\":\"celltypes\",\"confirmed\":true,\"by\":$1,\"replicate\":\"$2\"}"; prep run crc compare; }
load A
prep add crc compare; compare '"MMR","reference":"pMMR"' imageid; save C1
compare '"MMR","reference":"pMMR"' patient; save C2
prep add crc compare; compare '"Group"' imageid; prep add crc compare; compare '"Group"' patient; save G3
load C2
prep add crc mixed_model; prep params crc mixed_model '{"what":"composition","source":"celltypes","by":"MMR","patient":"patient","reference":"pMMR"}'; prep run crc mixed_model; save M
prep add crc fold_change; prep params crc fold_change '{"source":"celltypes","by":"imageid","from":["CRC_35"],"to":["CRC_35b"]}'; prep run crc fold_change; save F
