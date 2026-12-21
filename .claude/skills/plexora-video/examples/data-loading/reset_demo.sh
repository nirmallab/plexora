#!/bin/bash
# reset_demo.sh <work dir> -- restore the folder the video browses, from <work>/src.
# Importing writes *.labels.pyramid.ome.tiff beside each mask, so every phase starts
# from pristine copies. The folder is filmed: keep it free of user names (default
# /Users/Shared/PlexoraDemo; PLEXORA_DEMO_DIR to move it, and stubs.mjs reads the same).
set -euo pipefail
W=$1; D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraDemo}
rm -rf "$D"; mkdir -p "$D"
cp -cR "$W/src/single/Sample_01" "$D/Sample_01" 2>/dev/null || cp -R "$W/src/single/Sample_01" "$D/Sample_01"
cp -cR "$W/src/dataset" "$D/Dataset" 2>/dev/null || cp -R "$W/src/dataset" "$D/Dataset"
