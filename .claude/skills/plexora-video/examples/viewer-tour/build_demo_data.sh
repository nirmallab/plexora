#!/bin/bash
# build_demo_data.sh <work dir>
# Pristine copies of the filmed data in <work>/src, named as the video shows them:
#   Sample_01/  Sample_01.ome.tif, Sample_01_mask.ome.tif, Sample_01.csv  = Orion CRC crop C34
#               (tumour glands beside a band of immune cells: the image the tour follows)
#   Sample_02/  the same for crop C37 (the image the rendering is pasted onto)
#   New_image/  New_image.ome.tif = C34 with the channel names taken out of its OME-XML
#               (the viewer then shows "Channel 1..19"), and channel_names.csv beside it
# Source (required): PLEXORA_DEMO_ORION = the Orion tutorial bundle folder (publish/, staging/).
set -euo pipefail
W=$1; O=${PLEXORA_DEMO_ORION:?set PLEXORA_DEMO_ORION}; PY=${PLEXORA_PYTHON:-python}
rm -rf "$W/src"; mkdir -p "$W/src"
i=1
for c in C34 C37; do
  d=$W/src/Sample_0$i; mkdir -p "$d"
  cp "$O/publish/orion-crc_$c.ome.tif" "$d/Sample_0$i.ome.tif"
  cp "$O/publish/orion-crc_${c}_cellMask.ome.tif" "$d/Sample_0${i}_mask.ome.tif"
  cp "$O/staging/cells/$c.csv" "$d/Sample_0$i.csv"
  i=$((i + 1))
done
mkdir -p "$W/src/New_image"
cp "$O/publish/orion-crc_C34.ome.tif" "$W/src/New_image/New_image.ome.tif"
"$PY" "$(dirname "$0")/unname_channels.py" "$W/src/New_image/New_image.ome.tif" "$W/src/New_image/channel_names.csv"
echo "demo data in $W/src"
