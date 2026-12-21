#!/bin/bash
# build_demo_data.sh <work dir>
# Pristine copies of the filmed data in <work>/src, named as the video shows them:
#   Sample_01/  Sample_01.ome.tif, Sample_01_mask.ome.tif, Sample_01.csv = Orion CRC crop C34
#               (tumour glands beside a band of immune cells), and Sample_01_QuPath.geojson:
#               two annotations, "Tumour core" (class Tumor) and "Immune aggregate" (class
#               Immune), made by QuPath itself from qupath/make_rois.groovy and written with
#               its own GeoJSON exporter. The outlines in the script were traced from the
#               cell table (Pan-CK-positive and CD45-dense cells, simplified).
# Needs: PLEXORA_DEMO_ORION = the Orion tutorial bundle folder (publish/, staging/);
#        QUPATH = the QuPath executable (QuPath 0.7: <app>/Contents/MacOS/QuPath-0.7.0-arm64).
set -euo pipefail
W=$1; O=${PLEXORA_DEMO_ORION:?set PLEXORA_DEMO_ORION}; Q=${QUPATH:?set QUPATH}
X=$(cd "$(dirname "$0")" && pwd)
rm -rf "$W/src"; d=$W/src/Sample_01; mkdir -p "$d"
cp "$O/publish/orion-crc_C34.ome.tif" "$d/Sample_01.ome.tif"
cp "$O/publish/orion-crc_C34_cellMask.ome.tif" "$d/Sample_01_mask.ome.tif"
cp "$O/staging/cells/C34.csv" "$d/Sample_01.csv"
"$Q" script -i "$d/Sample_01.ome.tif" -a "$d/Sample_01_QuPath.geojson" "$X/qupath/make_rois.groovy" 2>&1 \
  | grep -E "annotations:|wrote" || { echo "QuPath export failed"; exit 1; }
echo "demo data in $W/src"
