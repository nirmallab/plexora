#!/bin/bash
# reset_demo.sh <work dir> -- restore the folder the app reads, from <work>/src.
# Importing writes *.labels.pyramid.ome.tiff beside the mask, so every build starts
# from pristine copies. Default /Users/Shared/PlexoraSegmentation/images (PLEXORA_DEMO_DIR to move
# it; stubs.mjs and prep.mjs read the same). Keep it free of user names: it can be filmed.
set -euo pipefail
W=$1; D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraSegmentation/images}
rm -rf "$D"; mkdir -p "$D"
for s in "$W"/src/*/; do n=$(basename "$s"); cp -cR "$s" "$D/$n" 2>/dev/null || cp -R "$s" "$D/$n"; done
