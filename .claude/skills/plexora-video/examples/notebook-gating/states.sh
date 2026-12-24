#!/bin/bash
# states.sh <work dir> [from]  -- the states the takes start from, each made from the one before through the app's
# own screens (state A is state.sh's), about 8 minutes in all:
#   B   log normalisation chosen, an empty Gate step          C   the gates of gates.json on Sample_5
#   D   Done: the other samples fitted                        D2  CD45 corrected on the data, Done again
#   E   Cell types from gates run, its colours                F   the gates Check these named corrected, run again
#   G   Combine with their types
set -euo pipefail
W=$1; FROM=${2:-B}; X=$(cd "$(dirname "$0")" && pwd)
cp "$X/prep.mjs" "$X/stubs.mjs" "$X/gates.json" "$X/colors.json" "$X/fix.json" "$W"/
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
fix() { python3 -c "import json;print(json.dumps(json.load(open('$X/fix.json'))['$1']))"; }
on=0
for s in B C D D2 E F G; do
  if [ $on = 0 ]; then [ "$s" = "$FROM" ] || { prev=$s; continue; }; on=1; bash "$X/snap.sh" load "$W" "${prev:-A}" | tail -1; fi
  case $s in
    B) prep lognorm Sample_5; prep add skin gate ;;
    C) prep gates Sample_5 gates.json ;;
    D) prep gatedone skin ;;
    D2) prep fold skin gate; prep regate skin CD45 '{"Sample_1":7.5,"Sample_2":6.9,"Sample_3":7.5,"Sample_4":7.2}'; prep gatedone skin ;;
    E) prep add skin celltypes; prep celltypes skin run; prep colors skin celltypes colors.json ;;
    F) prep fold skin gate; for m in CD11c CD20L CTLA4 PD1; do prep regate skin $m "$(fix $m)"; done; prep gatedone skin; prep fold skin celltypes; prep run skin celltypes ;;
    G) prep fold skin celltypes; prep celltypes skin combine ;;
  esac
  save "$s"
done
