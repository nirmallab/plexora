#!/bin/bash
# build_demo_data.sh <work dir> -- pristine copies of the filmed data in <work>/src, named
# as the video shows them. Sample_01 = Orion CRC crop $PV_SAMPLE (default C39): image,
# cell mask and the authors' cell table, straight from the bundle.
# Needs PLEXORA_DEMO_ORION = the Orion tutorial bundle folder (publish/, staging/).
set -euo pipefail
W=$1; O=${PLEXORA_DEMO_ORION:?set PLEXORA_DEMO_ORION}; C=${PV_SAMPLE:-C39}
rm -rf "$W/src"; d=$W/src/Sample_01; mkdir -p "$d"
cp "$O/publish/orion-crc_$C.ome.tif" "$d/Sample_01.ome.tif"
cp "$O/publish/orion-crc_${C}_cellMask.ome.tif" "$d/Sample_01_mask.ome.tif"
cp "$O/staging/cells/$C.csv" "$d/Sample_01.csv"
echo "demo data ($C) in $W/src"
