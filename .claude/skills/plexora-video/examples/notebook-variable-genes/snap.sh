#!/bin/bash
# snap.sh save|load <work dir> <name>  -- the notebook as it stands between takes: the data root, the demo
# tables' results folder and the scratch home's record of what each step wrote (without it a step loaded from an
# earlier state reads "Needs fixing: changed by another notebook"), cloned (APFS, no space) with the server stopped, so a take that runs something for real
# can be filmed again from the same start. Kept in <work>/snaps/<name>. Nothing is deleted: what a load or a
# second save replaces is moved to <work>/snaps/old-<time>.
set -euo pipefail
OP=$1; W=$2; N=$3; X=$(cd "$(dirname "$0")" && pwd)
DR=${PV_DATA_ROOT:-/Users/Shared/PlexoraPatternProjects}; DD=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraPattern}/Colon
BR="$W/home/Library/Application Support/spatialbridge"
S=$W/snaps/$N; OLD=$W/snaps/old-$(date +%H%M%S)
# a finished step is written to the working file a few seconds later
[ "$OP" = save ] && sleep 10
gone() { local p; p=$(cat "$W/server.pid" 2>/dev/null) || return 0; kill "$p" 2>/dev/null || return 0; for _ in $(seq 60); do kill -0 "$p" 2>/dev/null || return 0; sleep 1; done; kill -9 "$p" 2>/dev/null || true; }   # the old server, until it has let go of the port
gone
mkdir -p "$OLD"
if [ "$OP" = save ]; then
  [ -d "$S" ] && mv "$S" "$OLD/snap"
  mkdir -p "$S"; cp -Rc "$DR" "$S/root"; cp "$W/ids.json" "$S/"
  [ -d "$DD/scimap_analysis" ] && cp -Rc "$DD/scimap_analysis" "$S/analysis" || true
  [ -d "$BR" ] && cp -Rc "$BR" "$S/bridge" || true
else
  [ -d "$S/root" ] || { echo "no snapshot $N"; exit 1; }
  mv "$DR" "$OLD/root"; cp -Rc "$S/root" "$DR"; cp "$S/ids.json" "$W/"
  [ -d "$DD/scimap_analysis" ] && mv "$DD/scimap_analysis" "$OLD/analysis" || true
  [ -d "$S/analysis" ] && cp -Rc "$S/analysis" "$DD/scimap_analysis" || true
  if [ -d "$S/bridge" ]; then [ -d "$BR" ] && mv "$BR" "$OLD/bridge"; cp -Rc "$S/bridge" "$BR"; fi
fi
PV_KEEP_DATA=1 bash "$X/serve.sh" "$W"
