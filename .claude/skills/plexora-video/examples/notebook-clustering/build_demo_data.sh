#!/bin/bash
# build_demo_data.sh -- the files the video uses, in /Users/Shared/PlexoraClusters (PLEXORA_DEMO_DIR),
# all copies (the notebook writes its results folder beside a table). On APFS they are clones, so the
# 66 GB image takes no space.
#   PLEXORA_DEMO_TABLES  five cell tables (quoted paths, one per line), in the order Sample_1..Sample_5
#   PLEXORA_DEMO_IMAGE   the image of the LAST table (OME-TIFF), PLEXORA_DEMO_MASK its cell mask
set -euo pipefail
D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraClusters}
: "${PLEXORA_DEMO_TABLES:?set PLEXORA_DEMO_TABLES}" "${PLEXORA_DEMO_IMAGE:?}" "${PLEXORA_DEMO_MASK:?}"
rm -rf "$D"; mkdir -p "$D/Skin" "$D/Images"
i=1
while IFS= read -r f; do [ -n "$f" ] || continue; cp "$f" "$D/Skin/Sample_$i.csv"; i=$((i + 1)); done <<< "$PLEXORA_DEMO_TABLES"
n=$((i - 1))
cp -c "$PLEXORA_DEMO_IMAGE" "$D/Images/Sample_$n.ome.tif"
cp -c "$PLEXORA_DEMO_MASK" "$D/Images/Sample_${n}_mask.ome.tif"
echo "demo data in $D ($n tables)"
