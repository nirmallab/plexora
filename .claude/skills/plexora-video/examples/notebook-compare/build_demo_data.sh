#!/bin/bash
# build_demo_data.sh -- the files the video uses, in /Users/Shared/PlexoraCompare (PLEXORA_DEMO_DIR), all copies: one crop
# or two for each of 33 patients of the Orion colorectal study, a cell table, an image and its cell mask, and patients.csv.
#   PLEXORA_DEMO_ORION  the Orion tutorial data: bundle/ (twelve of the patients), cohort/ (the others and ten second regions, cut_crops.py) and
#                       inspect/clinical.csv (the paper's Supplementary Table 3)
set -euo pipefail
D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraCompare}; O=${PLEXORA_DEMO_ORION:?set PLEXORA_DEMO_ORION}
X=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$D/CRC" "$D/Images"
"${PLEXORA_PYTHON:-python3}" "$X/demo_data.py" "$O" "$D"
