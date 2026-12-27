#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, no spatial step
# yet. ~5 minutes.
#   P1   Name groups: the five lymphocyte types under one name      P2   (from P1) Cell aggregates of that column
#   P3   the share in patches by repair status   P4   the same against chance   P5, P6   the two over three groups
#   P7   (from P2) Cell composition of the cell types, split by the patches
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
label() { (cd "$W" && node -e 'const i=JSON.parse(require("fs").readFileSync("ids.json"));fetch(`http://127.0.0.1:${process.env.PV_PORT}/plugins/scimap/api/notebooks/${i.crc}`).then(r=>r.json()).then(d=>console.log(d.view.notebook.cells.filter(c=>c.tool===process.argv[1]).pop().run.effective.label))' "$1"); }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
ONE='"B cell":"Lymphocyte","T cell":"Lymphocyte","CD4 T cell":"Lymphocyte","CD8 T cell":"Lymphocyte","Treg":"Lymphocyte"'
if [ "${2:-}" != after ]; then  # states.sh <work dir> after: P3 to P7 again, from P2
load A
prep add crc name_groups; prep params crc name_groups "{\"source\":\"celltypes\",\"names\":{$ONE}}"; prep run crc name_groups; save P1
N=$(label name_groups); echo "names $N"
prep add crc aggregates; prep params crc aggregates "{\"source\":\"$N\",\"fixed\":[\"Epithelial\"],\"purity\":50,\"radius\":60,\"min_patch\":10}"; prep run crc aggregates; save P2
fi
load P2
R=$(label aggregates); echo "result $R"
compare() { load P2; prep add crc compare; prep params crc compare "{\"what\":\"result\",\"result\":\"$R$2\",\"replicate\":\"patient\",\"confirmed\":true,$3}"; prep run crc compare; save "$1"; }
compare P3 "" '"by":"MMR","reference":"pMMR"'
compare P4 _chance '"by":"MMR","reference":"pMMR"'
compare P5 "" '"by":"Group"'
compare P6 _chance '"by":"Group"'
load P2; prep add crc composition; prep params crc composition "{\"source\":\"celltypes\",\"split_by\":\"$R\"}"; prep run crc composition; save P7
