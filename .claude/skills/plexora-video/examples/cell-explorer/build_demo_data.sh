#!/bin/bash
# build_demo_data.sh <work dir>
# Pristine copies of the filmed data in <work>/src, named as the video shows them:
#   Sample_01/  Sample_01.ome.tif, Sample_01_mask.ome.tif = Orion CRC crop C34 (tumour
#               glands at the top right, immune-rich stroma below), and Sample_01.csv =
#               C34's cell table plus phenotype, leiden and
#               spatialDomains from the bundle's spatial checkpoint (make_table.py).
# Needs: PLEXORA_DEMO_ORION = the Orion tutorial bundle folder (publish/, staging/);
#        PLEXORA_PYTHON = the plexora environment's python (anndata, pandas).
set -euo pipefail
W=$1; O=${PLEXORA_DEMO_ORION:?set PLEXORA_DEMO_ORION}; PY=${PLEXORA_PYTHON:-python}
X=$(cd "$(dirname "$0")" && pwd)
rm -rf "$W/src"; d=$W/src/Sample_01; mkdir -p "$d"
cp "$O/publish/orion-crc_C34.ome.tif" "$d/Sample_01.ome.tif"
cp "$O/publish/orion-crc_C34_cellMask.ome.tif" "$d/Sample_01_mask.ome.tif"
"$PY" "$X/make_table.py" "$O/staging/cells/C34.csv" "$O/publish/orion-crc_checkpoint_spatial.h5ad" "$d/Sample_01.csv" | head -1
echo "demo data in $W/src"
