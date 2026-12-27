#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, no region yet.
# ~10 minutes.
#   R0   130 ROIs on 41 images, the ROIs step run     R1   Cell composition split by ROI, against Stroma
#   R2   the same without Epithelial, version 2       R3   and Marker expression, Tumor against Stroma, within each cell type
#   G2   the composition by repair status             G3   the same over three groups
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" 2>&1 | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
(cd "$W" && python3 "$X/rois/make.py" rois.json)
SET='"source":"celltypes","split_by":"ROI","against":"Stroma"'
load A
prep rois crc rois.json; save R0
prep add crc composition; prep params crc composition "{$SET}"; prep run crc composition; save R1
prep params crc composition "{$SET,\"leave_out\":[\"Epithelial\"]}"; prep run crc composition; save R2
prep add crc expression; prep params crc expression '{"source":"ROI","target":"Tumor","reference":"Stroma","labels":"celltypes"}'
prep run crc expression; save R3
compare() { load R3; prep add crc compare; prep params crc compare "{\"what\":\"result\",\"result\":\"roiEnrichment\",\"replicate\":\"patient\",\"confirmed\":true,$2}"; prep run crc compare; save "$1"; }
compare G2 '"by":"MMR","reference":"pMMR"'
compare G3 '"by":"Group"'
