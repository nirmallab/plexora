#!/bin/bash
# build_demo_data.sh <work dir> -- the dataset the notebook works on, as the video
# shows it: /Users/Shared/PlexoraNotebook/CRC/Sample_0N/ (image, mask, cell table),
# Sample_01..03 = Orion CRC crops C06, C27, C37 (the data-loading video's dataset).
# Copies, so nothing the app writes (pyramids, the notebook's results folder) lands
# beside the source data. Source: PLEXORA_DEMO_ORION = the Orion tutorial bundle
# (holds publish/ and staging/). PLEXORA_DEMO_DIR moves the demo folder.
set -euo pipefail
W=$1; O=${PLEXORA_DEMO_ORION:?set PLEXORA_DEMO_ORION}
D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraNotebook}
rm -rf "$D"; i=1
for c in C06 C27 C37; do
  d=$D/CRC/Sample_0$i; mkdir -p "$d"
  cp "$O/publish/orion-crc_$c.ome.tif" "$d/Sample_0$i.ome.tif"
  cp "$O/publish/orion-crc_${c}_cellMask.ome.tif" "$d/Sample_0${i}_mask.ome.tif"
  cp "$O/staging/cells/$c.csv" "$d/Sample_0$i.csv"
  i=$((i + 1))
done
echo "demo data in $D/CRC"
