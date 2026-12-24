#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A
# (state.sh) and saved with snap.sh. ~8 minutes. The marker list is the step's own: every marker of the table
# (background, autofluorescence and the nuclear stains were left out when it was read).
#   U    Clustering on the uncorrected values: the clusters that follow one sample (take 15)
#   A1   Clustering added, not run: it offers Batch correction (take 20)
#   B1   Batch correction run, Clustering waiting (takes 25, 30)
#   C13  Clustering run at resolution 1.3: 50 clusters (takes 35, 50)
#   V    ... one marker's violins open (take 40)
#   M    ... Related clusters corrected by hand, tree.json (take 55)
#   M2   ... its groups merged: Name groups holds their names (take 60)
#   D    every cluster named, names.json, not saved (take 65)
#   N    ... saved, the cell types' colours, and a UMAP (takes 70, 75, and the scenes)
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@"); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$X/colors.json" "$X/names.json" "$X/tree.json" "$W"/
R='{"resolution":1.3}'
load A; prep add skin cluster; save A1; prep params skin cluster "$R"; prep run skin cluster; save U
load A; prep add skin batch; prep run skin batch; prep add skin cluster; save B1
prep params skin cluster "$R"; prep run skin cluster; save C13
prep fold skin cluster; prep violin skin 33 FOXP3; save V
load C13; prep tree skin "$(cat "$X/tree.json")"; save M
prep merge skin; save M2
prep params skin name_groups "$(cat "$X/names.json")"; save D
prep run skin name_groups; prep colors skin named colors.json
prep add skin umap; prep params skin umap '{"seed":0}'; prep run skin umap; save N
