#!/bin/bash
# build_demo_data.sh <work dir>
# Pristine copies of the filmed data in <work>/src, named as the video shows them:
#   Sample_01/  Sample_01.ome.tif, Sample_01_mask.ome.tif, Sample_01.csv = Orion CRC crop C34
#               (19 channels; tumour glands beside a band of immune cells; the cell table
#               holds raw mean intensities, so the first open asks for log normalisation)
#   Sample_02/  the same for crop C35 (no B cells: CD20 has no genuine positives there)
# Source (required): PLEXORA_DEMO_ORION = the Orion tutorial bundle folder (publish/, staging/).
set -euo pipefail
W=$1; O=${PLEXORA_DEMO_ORION:?set PLEXORA_DEMO_ORION}
rm -rf "$W/src"
for pair in "01 C34" "02 C35"; do
  set -- $pair; d=$W/src/Sample_$1; mkdir -p "$d"
  cp "$O/publish/orion-crc_$2.ome.tif" "$d/Sample_$1.ome.tif"
  cp "$O/publish/orion-crc_$2_cellMask.ome.tif" "$d/Sample_$1_mask.ome.tif"
  cp "$O/staging/cells/$2.csv" "$d/Sample_$1.csv"
done
echo "demo data in $W/src"
