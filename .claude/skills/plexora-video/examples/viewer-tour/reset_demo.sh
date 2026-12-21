#!/bin/bash
# reset_demo.sh <work dir> -- restore the folder the video browses, from <work>/src.
# Importing writes *.labels.pyramid.ome.tiff beside each mask, so every build starts
# from pristine copies. The folder is filmed: keep it free of user names (default
# /Users/Shared/PlexoraDemo; PLEXORA_DEMO_DIR to move it, and stubs.mjs reads the same).
set -euo pipefail
W=$1; D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraDemo}
rm -rf "$D"; mkdir -p "$D"
for s in "$W"/src/*/; do n=$(basename "$s"); cp -cR "$s" "$D/$n" 2>/dev/null || cp -R "$s" "$D/$n"; done
