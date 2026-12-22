#!/bin/bash
# serve.sh <work dir> <root name>  (Segment & Quantify video)
# -- (re)start the scratch Plexora on :$PORT with an
# empty data root (PV_DATA_ROOT, default <work>/data-<root>; build.sh puts it under
# /Users/Shared, free of user names, in case a path is filmed) and
# HOME <work>/home-<root> (settings such as a
# default save folder live under HOME), the real licence dir, no library, no token.
# PLEXORA_SRC = the plexora checkout to run (default: the repo holding this script);
# its sibling packages (spatialagents, spatialbridge, biocognia-*) go on PYTHONPATH.
# PLEXORA_PYTHON = the plexora environment's python (default: python on PATH).
# PV_KEEP_DATA=1 keeps the data root and HOME as they are (build.sh --from).
set -euo pipefail
W=$1; R=$2; X=$(cd "$(dirname "$0")" && pwd)
SRC=${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}; B=$(dirname "$SRC")
PY=${PLEXORA_PYTHON:-python}; PORT=${PV_PORT:-8796}
LIC=$("$PY" -c "from platformdirs import user_config_dir; print(user_config_dir('biocognia', 'nirmallab', roaming=False))")
[ -f "$W/server.pid" ] && kill "$(cat "$W/server.pid")" 2>/dev/null && sleep 1 || true
DR=${PV_DATA_ROOT:-$W/data-$R}
[ "${PV_KEEP_DATA:-0}" = 1 ] || rm -rf "$DR" "$W/home-$R"; mkdir -p "$DR" "$W/home-$R"
# The first-time setup is filmed for real: the scratch data root has no .runtimes and the
# scratch HOME no model weights, so "Set up segmentation" installs torch into
# <data root>/.runtimes and downloads InstanSeg into <HOME>/Library/Caches/scimappro.
# first-run/usercustomize.py hides this environment's own torch from the server process
# (not from pip or the worker), as the desktop app's Python has none.
cd "$SRC"
PV_HIDE_TORCH=1 HOME="$W/home-$R" BIOCOGNIA_DIR="$LIC" PLEXORA_LIBRARY_PATH="" PLEXORA_DATA_PATH="$DR" \
PYTHONPATH="$X/first-run:$SRC:$B/spatialagents/src:$B/spatialbridge/src:$B/biocognia-markers/src:$B/biocognia-intelligence/src" \
  nohup "$PY" -m plexora --port "$PORT" --no-browser --no-token > "$W/server-$R.log" 2>&1 &
echo $! > "$W/server.pid"
for i in $(seq 300); do curl -sf -o /dev/null http://127.0.0.1:$PORT/ && { echo "server up ($R)"; exit 0; }; sleep 1; done
echo "server failed"; tail -30 "$W/server-$R.log"; exit 1
