#!/bin/bash
# build_demo_data.sh <work dir> -- the files the video loads, as it shows them, in
# /Users/Shared/PlexoraNotebookData (PLEXORA_DEMO_DIR), all copies (the notebook writes its
# results folder beside a table, and may write into an .h5ad it uses in place):
#   CRC/Sample_01..03.csv       Orion CRC crops C06, C27, C37 (PLEXORA_DEMO_ORION = the Orion
#                               tutorial bundle): the CSV track
#   Tonsil/tonsil.csv           the public CODEX tonsil (SPACEc) cells.csv (PLEXORA_DEMO_TONSIL =
#                               its folder): one image holding two pieces of tissue, for Tissue
#                               pieces (the IMC mosaic's 14 ROIs sit too close: SCIMAP Pro finds one)
#   AnnData/example.h5ad        SCIMAP Pro's example AnnData (PLEXORA_DEMO_H5AD)
#   Images/Sample_01.ome.tif    Orion C06's image: the start page sends an image to Plexora's import
#   SpatialData/ovarian_xenium.zarr  a table-only SpatialData store made by make_spatialdata.py
#                               from the public 10x Xenium ovarian run (PLEXORA_DEMO_XENIUM)
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
O=${PLEXORA_DEMO_ORION:?set PLEXORA_DEMO_ORION}; T=${PLEXORA_DEMO_TONSIL:?set PLEXORA_DEMO_TONSIL}
H=${PLEXORA_DEMO_H5AD:?set PLEXORA_DEMO_H5AD}; XE=${PLEXORA_DEMO_XENIUM:?set PLEXORA_DEMO_XENIUM}
PY=${PLEXORA_PYTHON:-python}
D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraNotebookData}
rm -rf "$D"; mkdir -p "$D/CRC" "$D/Tonsil" "$D/AnnData" "$D/SpatialData" "$D/Images"
i=1
for c in C06 C27 C37; do cp "$O/staging/cells/$c.csv" "$D/CRC/Sample_0$i.csv"; i=$((i + 1)); done
cp "$T/cells.csv" "$D/Tonsil/tonsil.csv"
cp "$O/publish/orion-crc_C06.ome.tif" "$D/Images/Sample_01.ome.tif"
cp "$H" "$D/AnnData/example.h5ad"
if [ ! -d "$W/ovarian_xenium.zarr" ]; then "$PY" -I "$X/make_spatialdata.py" "$XE" "$W/ovarian_xenium.zarr" 2>/dev/null; fi
cp -R "$W/ovarian_xenium.zarr" "$D/SpatialData/"
echo "demo data in $D"
