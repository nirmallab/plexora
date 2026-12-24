#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A
# (state.sh) and saved with snap.sh. ~6 minutes.
#   U    Clustering on the uncorrected values: the clusters that follow one sample (take 15)
#   A1   Clustering added, not run: it offers Batch correction (take 20)
#   B1   Batch correction run on the 14 markers, Clustering waiting (take 30)
#   C06  Clustering run at resolution 0.6 (take 35)
#   C10  ... at 1.0 (takes 50, 60)
#   D    Name groups with every cluster named, not saved (take 65)
#   N    ... saved, the cell types' colours, and a UMAP (takes 70, 75, and the scenes)
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@"); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$X/colors.json" "$X/names.json" "$W"/
M='["CD45","CD3e","CD4","CD8a","FOXP3","CD20L","CD11c","CD68","CD163","CD31","SMA","Ecad","SOX10","MART1"]'
load A; prep add skin cluster; prep params skin cluster "{\"markers\":$M}"; prep run skin cluster; save U
load A; prep add skin cluster; save A1
load A; prep add skin batch; prep params skin batch "{\"markers\":$M}"; prep run skin batch; prep add skin cluster; save B1
prep run skin cluster; save C06
prep params skin cluster '{"resolution":1.0}'; prep run skin cluster; save C10
prep add skin name_groups; prep params skin name_groups "$(cat "$X/names.json")"; save D
prep run skin name_groups; prep colors skin named colors.json
prep add skin umap; prep params skin umap '{"seed":0}'; prep run skin umap; save N
