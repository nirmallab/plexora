#!/bin/bash
# build_demo_data.sh <work dir>
# Pristine copy of the filmed image in <work>/src, named as the video shows it:
#   Sample_01/Sample_01.ome.tif = Orion CRC crop C34 (2065 x 2065 px, 0.325 µm/px,
#   19 channels: tumour glands at the top right, immune-rich stroma below). No mask and
#   no cell table: the video makes them.
# Needs: PLEXORA_DEMO_ORION = the Orion tutorial bundle folder (publish/).
set -euo pipefail
W=$1; O=${PLEXORA_DEMO_ORION:?set PLEXORA_DEMO_ORION}
rm -rf "$W/src"; d=$W/src/Sample_01; mkdir -p "$d"
cp "$O/publish/orion-crc_C34.ome.tif" "$d/Sample_01.ome.tif"
echo "demo data in $W/src"
