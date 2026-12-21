#!/bin/bash
# build_demo_data.sh <work dir>
# Pristine copies of the filmed data in <work>/src, named as the video shows them:
#   single/Sample_01/  Sample_01.ome.tif, Sample_01_mask.ome.tif, Sample_01.csv, markers.csv
#                      = MCMICRO exemplar-001 (registration/, segmentation/unmicst-*/cell.ome.tif,
#                        quantification/*_cell.csv, markers.csv)
#   dataset/Sample_0N/ Sample_0N.ome.tif, Sample_0N_mask.ome.tif, Sample_0N.csv
#                      = Orion CRC crops C06, C27, C37 (bundle publish/ images + masks, staging/cells/*.csv)
# Sources (required): PLEXORA_DEMO_EXEMPLAR = the exemplar-001 folder,
#                     PLEXORA_DEMO_ORION    = the Orion tutorial bundle folder (holds publish/ and staging/).
set -euo pipefail
W=$1; E=${PLEXORA_DEMO_EXEMPLAR:?set PLEXORA_DEMO_EXEMPLAR}; O=${PLEXORA_DEMO_ORION:?set PLEXORA_DEMO_ORION}
rm -rf "$W/src"; mkdir -p "$W/src/single/Sample_01"
S=$W/src/single/Sample_01
cp "$E/registration/exemplar-001.ome.tif" "$S/Sample_01.ome.tif"
cp "$E/segmentation/unmicst-exemplar-001/cell.ome.tif" "$S/Sample_01_mask.ome.tif"
cp "$E/quantification/exemplar-001--unmicst_cell.csv" "$S/Sample_01.csv"
cp "$E/markers.csv" "$S/markers.csv"
"${PLEXORA_PYTHON:-python}" "$(dirname "$0")/name_channels.py" "$S/Sample_01.ome.tif" "$S/markers.csv"
i=1
for c in C06 C27 C37; do
  d=$W/src/dataset/Sample_0$i; mkdir -p "$d"
  cp "$O/publish/orion-crc_$c.ome.tif" "$d/Sample_0$i.ome.tif"
  cp "$O/publish/orion-crc_${c}_cellMask.ome.tif" "$d/Sample_0${i}_mask.ome.tif"
  cp "$O/staging/cells/$c.csv" "$d/Sample_0$i.csv"
  i=$((i + 1))
done
echo "demo data in $W/src"
