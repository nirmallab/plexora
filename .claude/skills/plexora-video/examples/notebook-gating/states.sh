#!/bin/bash
# states.sh <work dir> [from]  -- the states the takes start from, each made from the one before through the app's
# own screens (state A is state.sh's), about 10 minutes in all:
#   B   log normalisation chosen, an empty Gate step          C   the gates of gates.json on CRC_04
#   D   the other twelve images' gates                        E   Auto gate the rest, CD45RO in CRC_27, Apply gates
#   F   Cell types from gates run, with its own subtype       G   the gates Check these named corrected, run again
#   H   Combine with their types
set -euo pipefail
W=$1; FROM=${2:-B}; X=$(cd "$(dirname "$0")" && pwd)
cp "$X/prep.mjs" "$X/stubs.mjs" "$X/gates.json" "$X/colors.json" "$X/fix.json" "$W"/
prep() { (cd "$W" && node prep.mjs "$@" | tail -1); }
save() { bash "$X/snap.sh" save "$W" "$1" | tail -1; }
fix() { python3 -c "import json;print(json.dumps(json.load(open('$X/fix.json'))['$1']))"; }
on=0
for s in B C D E F G H; do
  if [ $on = 0 ]; then [ "$s" = "$FROM" ] || { prev=$s; continue; }; on=1; bash "$X/snap.sh" load "$W" "${prev:-A}" | tail -1; fi
  case $s in
    B) prep lognorm CRC_04; prep add crc gate ;;
    C) prep gates CRC_04 gates.json ;;
    D) for c in 06 08 16 21 23 27 30 34 35 37 39 40; do prep gates CRC_$c gates.json; done ;;
    E) prep fold crc gate; prep gate crc auto; prep regate crc CD45RO '{"CRC_27":6.07}'; prep gate crc apply ;;
    F) prep add crc celltypes; prep fold crc celltypes; prep celltypes crc custom Colon "Colorectal cancer"; prep colors crc celltypes colors.json ;;
    G) prep fold crc gate; for m in CD45 CD20 CD163; do prep regate crc $m "$(fix $m)"; done; prep gate crc apply; prep fold crc celltypes; prep run crc celltypes ;;
    H) prep fold crc celltypes; prep celltypes crc combine ;;
  esac
  save "$s"
done
