#!/bin/bash
# states.sh <work dir>  -- the states between the takes, each made through the app's own steps from state A of the
# Compare groups video (../notebook-compare/state.sh, same work dir and demo folder): the cells named, no spatial step
# yet. ~5 minutes.
#   P1   CD8 T cell + Macrophage + Treg, 60 px             P2   (from P1) the same with Epithelial held in place, version 2
#   P3   the zone against chance by repair status          P4   the zone's size by repair status
#   P5   the zone against chance over three groups         P6   its size over three groups
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/
SET='"source":"celltypes","types":["CD8 T cell","Macrophage","Treg"],"radius":60'
if [ "${2:-}" != compare ]; then  # states.sh <work dir> compare: P3 to P6 again, from P2
load A
prep add crc proximity; prep params crc proximity "{$SET}"; prep run crc proximity; save P1
prep params crc proximity "{$SET,\"fixed\":[\"Epithelial\"]}"; prep run crc proximity; save P2
fi
load P2
R=$(cd "$W" && node -e 'const i=JSON.parse(require("fs").readFileSync("ids.json"));fetch(`http://127.0.0.1:${process.env.PV_PORT}/plugins/scimap/api/notebooks/${i.crc}`).then(r=>r.json()).then(d=>console.log(d.view.notebook.cells.filter(c=>c.tool==="proximity").pop().run.effective.label))')
echo "result $R"
compare() { load P2; prep add crc compare; prep params crc compare "{\"what\":\"result\",\"result\":\"$R$2\",\"replicate\":\"patient\",\"confirmed\":true,$3}"; prep run crc compare; save "$1"; }
compare P3 _overlap '"by":"MMR","reference":"pMMR"'
compare P4 "" '"by":"MMR","reference":"pMMR"'
compare P5 _overlap '"by":"Group"'
compare P6 "" '"by":"Group"'
